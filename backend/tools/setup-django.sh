#!/bin/bash

###############################################################################
# EC2 Setup Script for the Django API (api.smiling.social)
#
# Provisions a fresh Ubuntu EC2 instance to run the Django API with gunicorn
# behind nginx (unix socket). In production this EC2 sits behind an ALB
# (alb.smiling.social) which is fronted by CloudFront (api.smiling.social), so
# TLS terminates at the edge and nginx here listens on plain HTTP :80.
#
# The WEBSITE is NOT served from this host — smiling.social / www are a static
# SPA in S3 (bucket smiling-social-web) behind CloudFront. Publish it with
# website/deploy-web.sh, not this script.
#
# Repo layout on the host (matches production): the repo is cloned into
#   $APP_DIR/pos              -> REPO_DIR
# so Django lives at
#   $APP_DIR/pos/backend      -> BACKEND_DIR   (manage.py, requirements.txt)
# and the venv and .env sit beside the clone, outside the git working tree, where
# a pull or checkout cannot touch them:
#   $APP_DIR/venv             -> VENV_DIR      (override with --venv-dir)
#   $APP_DIR/.env             -> ENV_FILE      (override with --env-file)
#
# A full run is for FRESH hosts only: it moves an existing $APP_DIR aside. On a
# host that is already live, use --refresh-scripts (see docs/deployment.md), which
# rewrites ~/update-app.sh and ~/status_check.sh and touches nothing else.
#
# Usage:
#   ./setup-django.sh \
#     --django-secret-key "your-secret-key" \
#     --email-user "your-email@gmail.com" \
#     --email-pass "your-app-password" \
#     --openrouter-api-key "your-openrouter-key" \
#     --aws-access-key-id "your-aws-access-key" \
#     --aws-secret-access-key "your-aws-secret-key" \
#     --aws-region "us-east-1" \
#     --aws-storage-bucket "goodvibesonly-images" \
#     --aws-compressed-bucket "goodvibesonly-imagescompressed" \
#     --db-name "smilingdb" \
#     --db-user "smilingapp" \
#     --db-password "db-password" \
#     --db-host "cluster.xxxxx.rds.amazonaws.com" \
#     --db-port "5432" \
#     --git-repo "https://github.com/user/repo.git" \
#     --project-name "pos_backend" \
#     --domain "api.smiling.social" \
#     --frontend-domain "smiling.social" \
#     --admin-ip-allowlist "1.2.3.4" \
#     --admin-email "admin@smiling.social"
###############################################################################

set -e  # Exit on any error

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Default Configuration Variables
DOMAIN="api.smiling.social"           # API host (public, via CloudFront -> ALB)
FRONTEND_DOMAIN="smiling.social"      # website host; used only to build CORS/CSRF origins
APP_DIR="/var/www/smiling-social"
REPO_DIR="$APP_DIR/pos"               # repo is cloned here (nested, matches prod)
BACKEND_DIR="$REPO_DIR/backend"       # Django project root (manage.py lives here)
VENV_DIR="$APP_DIR/venv"              # beside the clone, outside the git working tree
ENV_FILE="$APP_DIR/.env"              # same; see validate_paths for where it may go
GIT_REPO=""
PROJECT_NAME=""                       # Django project package, e.g. pos_backend
APP_USER="ubuntu"
ADMIN_EMAIL="admin@smiling.social"    # used for Let's Encrypt notifications (standalone only)

# Environment Variables (from command line)
DJANGO_SECRET_KEY=""
EMAIL_USER=""
EMAIL_PASS=""
OPENROUTER_API_KEY=""
AWS_ACCESS_KEY_ID=""
AWS_SECRET_ACCESS_KEY=""
AWS_REGION=""
AWS_STORAGE_BUCKET_NAME=""
AWS_COMPRESSED_STORAGE_BUCKET_NAME=""
DATABASE_NAME=""
DATABASE_USER=""
DATABASE_PASSWORD=""
DATABASE_HOST=""
DATABASE_PORT="5432"
ADMIN_IP_ALLOWLIST=""                 # optional: exact public IP(s) allowed to reach /admin
REDIS_URL=""                          # optional: enables queue mode + the classification worker
ANDROID_SHA256_CERT_FINGERPRINTS=""   # optional: lets the Android app use passkeys (issue #694)

# Set false by setup_log_rotation if logrotate rejects the config it writes, so
# print_summary can repeat the warning at the end of the run. Unlike a dead
# service, a bad logrotate config produces no symptom until the disk fills, so
# the one error line must not be left to scroll past.
LOGROTATE_CONFIG_VALID=true

# Set by --refresh-scripts: rewrite the scripts in ~ on a live host, and nothing else.
REFRESH_SCRIPTS_ONLY=false

###############################################################################
# Helper Functions
###############################################################################

print_status() {
    echo -e "${GREEN}==>${NC} $1"
}

print_error() {
    echo -e "${RED}ERROR:${NC} $1"
}

print_warning() {
    echo -e "${YELLOW}WARNING:${NC} $1"
}

check_root() {
    if [[ $EUID -eq 0 ]]; then
        print_error "This script should NOT be run as root. Run as ubuntu user."
        exit 1
    fi
}

print_usage() {
    cat << EOF
Usage: $0 [OPTIONS]

Required Options:
  --django-secret-key KEY       Django secret key
  --email-user EMAIL            Gmail address used to send verification emails
  --email-pass PASSWORD         Gmail app password
  --openrouter-api-key KEY      OpenRouter API key (gateway for the classifier cascade)
  --aws-access-key-id KEY       AWS access key ID
  --aws-secret-access-key KEY   AWS secret access key
  --aws-region REGION           AWS region (e.g., us-east-1)
  --aws-storage-bucket NAME     S3 bucket for original images
  --aws-compressed-bucket NAME  S3 bucket for compressed images
  --db-name NAME                Database name
  --db-user USER                Database user
  --db-password PASSWORD        Database password
  --db-host HOST                Database host
  --git-repo URL                Git repository URL
  --project-name NAME           Django project package name (e.g. pos_backend)

Optional:
  --db-port PORT                Database port (default: 5432)
  --domain DOMAIN               API host (default: api.smiling.social)
  --frontend-domain DOMAIN      Website host, for CORS/CSRF origins (default: smiling.social)
  --admin-ip-allowlist IPS      Comma-separated exact IPs allowed to reach /admin
  --redis-url URL               Redis URL (e.g. redis://localhost:6379/0). Setting this
                                enables queue mode: async classification runs in the
                                classification-worker service instead of eagerly in-process.
  --android-cert-fingerprints LIST
                                SHA-256 signing certificate fingerprints from Play
                                Console, comma separated. Without them the Android
                                app cannot use passkeys.
  --admin-email EMAIL           Admin email for Let's Encrypt (standalone TLS only)
  --venv-dir PATH               Absolute path of the Python venv, using only letters,
                                digits and . _ - / (default: $APP_DIR/venv)
  --env-file PATH               .env location (default: $APP_DIR/.env). Must be named .env
                                and sit in the backend directory or one of its parents,
                                because manage.py finds it by searching upward.
  --refresh-scripts             On an existing host, rewrite ~/update-app.sh and
                                ~/status_check.sh and exit. Needs none of the required
                                options, and changes nothing else on the host.
  --help                        Show this help message
EOF
    exit 0
}

parse_arguments() {
    while [[ $# -gt 0 ]]; do
        case $1 in
            --django-secret-key)     DJANGO_SECRET_KEY="$2"; shift 2 ;;
            --email-user)            EMAIL_USER="$2"; shift 2 ;;
            --email-pass)            EMAIL_PASS="$2"; shift 2 ;;
            --openrouter-api-key)    OPENROUTER_API_KEY="$2"; shift 2 ;;
            --aws-access-key-id)     AWS_ACCESS_KEY_ID="$2"; shift 2 ;;
            --aws-secret-access-key) AWS_SECRET_ACCESS_KEY="$2"; shift 2 ;;
            --aws-region)            AWS_REGION="$2"; shift 2 ;;
            --aws-storage-bucket)    AWS_STORAGE_BUCKET_NAME="$2"; shift 2 ;;
            --aws-compressed-bucket) AWS_COMPRESSED_STORAGE_BUCKET_NAME="$2"; shift 2 ;;
            --db-name)               DATABASE_NAME="$2"; shift 2 ;;
            --db-user)               DATABASE_USER="$2"; shift 2 ;;
            --db-password)           DATABASE_PASSWORD="$2"; shift 2 ;;
            --db-host)               DATABASE_HOST="$2"; shift 2 ;;
            --db-port)               DATABASE_PORT="$2"; shift 2 ;;
            --git-repo)              GIT_REPO="$2"; shift 2 ;;
            --project-name)          PROJECT_NAME="$2"; shift 2 ;;
            --domain)                DOMAIN="$2"; shift 2 ;;
            --frontend-domain)       FRONTEND_DOMAIN="$2"; shift 2 ;;
            --admin-ip-allowlist)    ADMIN_IP_ALLOWLIST="$2"; shift 2 ;;
            --redis-url)             REDIS_URL="$2"; shift 2 ;;
            --android-cert-fingerprints) ANDROID_SHA256_CERT_FINGERPRINTS="$2"; shift 2 ;;
            --admin-email)           ADMIN_EMAIL="$2"; shift 2 ;;
            --venv-dir)              VENV_DIR="$2"; shift 2 ;;
            --env-file)              ENV_FILE="$2"; shift 2 ;;
            --refresh-scripts)       REFRESH_SCRIPTS_ONLY=true; shift ;;
            --help)                  print_usage ;;
            *) print_error "Unknown option: $1"; print_usage ;;
        esac
    done

    validate_paths

    if [ "$REFRESH_SCRIPTS_ONLY" = true ]; then
        return 0
    fi

    # Validate required parameters
    local missing_params=()

    [[ -z "$DJANGO_SECRET_KEY" ]] && missing_params+=("--django-secret-key")
    [[ -z "$EMAIL_USER" ]] && missing_params+=("--email-user")
    [[ -z "$EMAIL_PASS" ]] && missing_params+=("--email-pass")
    [[ -z "$OPENROUTER_API_KEY" ]] && missing_params+=("--openrouter-api-key")
    [[ -z "$AWS_ACCESS_KEY_ID" ]] && missing_params+=("--aws-access-key-id")
    [[ -z "$AWS_SECRET_ACCESS_KEY" ]] && missing_params+=("--aws-secret-access-key")
    [[ -z "$AWS_REGION" ]] && missing_params+=("--aws-region")
    [[ -z "$AWS_STORAGE_BUCKET_NAME" ]] && missing_params+=("--aws-storage-bucket")
    [[ -z "$AWS_COMPRESSED_STORAGE_BUCKET_NAME" ]] && missing_params+=("--aws-compressed-bucket")
    [[ -z "$DATABASE_NAME" ]] && missing_params+=("--db-name")
    [[ -z "$DATABASE_USER" ]] && missing_params+=("--db-user")
    [[ -z "$DATABASE_PASSWORD" ]] && missing_params+=("--db-password")
    [[ -z "$DATABASE_HOST" ]] && missing_params+=("--db-host")
    [[ -z "$GIT_REPO" ]] && missing_params+=("--git-repo")
    [[ -z "$PROJECT_NAME" ]] && missing_params+=("--project-name")

    if [ ${#missing_params[@]} -gt 0 ]; then
        print_error "Missing required parameters:"
        for param in "${missing_params[@]}"; do
            echo "  $param"
        done
        echo ""
        print_usage
    fi
}

# manage.py calls load_dotenv() with no path, which searches upward from manage.py
# for a file named .env. systemd is told the path outright, so an .env that search
# cannot reach would give the services their config and leave every manage.py
# command (migrate, the update script) without it, falling back to dev defaults.
validate_paths() {
    local env_dir
    env_dir="$(dirname "$ENV_FILE")"
    if [[ "$(basename "$ENV_FILE")" != ".env" || "$BACKEND_DIR/" != "$env_dir/"* ]]; then
        print_error "--env-file must be a file named .env in $BACKEND_DIR or one of its parents, got: $ENV_FILE"
        exit 1
    fi

    # The update script changes into $BACKEND_DIR before activating this venv, and
    # systemd needs an absolute ExecStart, so a relative path breaks both. The path
    # also lands unquoted in shell and in unit files, which disagree on what is
    # special ('(' and '$' in shell, '%' in systemd, spaces in both). An allowlist
    # is simpler and safer than escaping it correctly for each of them.
    if [[ ! "$VENV_DIR" =~ ^/[A-Za-z0-9._/-]+$ ]]; then
        print_error "--venv-dir must be an absolute path using only letters, digits and . _ - /, got: $VENV_DIR"
        exit 1
    fi
}

# load_dotenv() stops at the first .env it finds, so one nearer to manage.py than
# $ENV_FILE wins: manage.py would run (and migrate) against different config from
# the services. Kept apart from validate_paths because that runs before a full
# provision moves any old tree aside, and only the tree after that step matters.
reject_shadowing_env() {
    local dir="$BACKEND_DIR" env_dir
    env_dir="$(dirname "$ENV_FILE")"
    # Compare directories, not "$dir/.env": dirname normalizes a path like
    # /a//.env, so the file path itself might never match and the walk never stop.
    while [ "$dir" != "$env_dir" ] && [ "$dir" != "/" ]; do
        # -ef, not a string compare: a link to $ENV_FILE is the same config.
        if [ -e "$dir/.env" ] && [ ! "$dir/.env" -ef "$ENV_FILE" ]; then
            print_error "$dir/.env shadows $ENV_FILE: manage.py would load it, but systemd loads $ENV_FILE."
            print_error "Move it aside, or pass --env-file $dir/.env if that is the live config."
            exit 1
        fi
        dir="$(dirname "$dir")"
    done
}

# Quote a value for a KEY="value" line in the generated .env. Secrets/passwords
# commonly contain spaces or '#', which python-dotenv and systemd EnvironmentFile
# both truncate/misparse when unquoted. We escape backslashes and double quotes
# so the double-quoted form is safe; both dotenv and systemd strip the quotes.
env_quote() {
    local v="$1"
    v="${v//\\/\\\\}"   # escape backslashes first
    v="${v//\"/\\\"}"   # then escape double quotes
    printf '"%s"' "$v"
}

###############################################################################
# Main Setup Functions
###############################################################################

update_system() {
    print_status "Updating system packages..."
    sudo apt update
    sudo apt upgrade -y
}

install_dependencies() {
    # logrotate is load-bearing here, not incidental: Django's WatchedFileHandler
    # deliberately never rotates the shared log itself (issue #484), so logrotate
    # is the only thing that does. Ubuntu's server images ship it, but a minimal
    # or container base may not — declare it rather than inherit it, or the log
    # grows until it fills the disk.
    print_status "Installing system dependencies..."
    sudo apt install -y \
        python3-pip \
        python3-venv \
        python3-dev \
        nginx \
        postgresql-client \
        git \
        certbot \
        python3-certbot-nginx \
        build-essential \
        libpq-dev \
        curl \
        ufw \
        logrotate
}

setup_firewall() {
    print_status "Configuring firewall..."
    sudo ufw --force enable
    sudo ufw allow OpenSSH
    sudo ufw allow 'Nginx Full'
    sudo ufw status
}

clone_repository() {
    print_status "Cloning application repository into $REPO_DIR..."

    if [ -d "$APP_DIR" ]; then
        print_warning "Directory $APP_DIR already exists. Backing up..."
        sudo mv "$APP_DIR" "${APP_DIR}.backup.$(date +%Y%m%d_%H%M%S)"
    fi

    sudo mkdir -p "$APP_DIR"
    sudo chown $APP_USER:$APP_USER "$APP_DIR"

    # Clone into the nested pos/ directory so paths match production:
    #   $APP_DIR/pos/backend
    git clone "$GIT_REPO" "$REPO_DIR"
}

setup_python_environment() {
    print_status "Setting up Python virtual environment..."
    cd "$BACKEND_DIR"

    python3 -m venv "$VENV_DIR"
    source "$VENV_DIR/bin/activate"

    pip install --upgrade pip
    pip install wheel

    if [ -f requirements.txt ]; then
        pip install -r requirements.txt
    else
        print_error "requirements.txt not found in $BACKEND_DIR!"
        exit 1
    fi

    deactivate
}

create_env_file() {
    print_status "Creating .env file at $ENV_FILE ..."

    # Derived defaults for the internet-facing config. ALLOWED_HOSTS gates which
    # Host headers Django accepts (missing => 400 DisallowedHost). CSRF/CORS lists
    # let the website origin log in and call the API cross-origin. FRONTEND_BASE_URL
    # is where the email-verification link points.
    #
    # SECURE_SSL_REDIRECT stays False: with the nginx X-Forwarded-Proto map below,
    # Django correctly sees viewer-HTTPS, but the ALB health check hits nginx over
    # plain HTTP with no X-Forwarded-Proto — SECURE_SSL_REDIRECT=True would 301 that
    # probe and mark the target unhealthy. HTTPS is enforced at the CloudFront viewer
    # protocol policy, so a Django-level redirect is unnecessary.
    #
    # (DJANGO_DEBUG is intentionally not written: settings.py hard-codes DEBUG=False.)
    local allowed_hosts="$DOMAIN,localhost,127.0.0.1"
    local csrf_origins="https://$DOMAIN,https://$FRONTEND_DOMAIN,https://www.$FRONTEND_DOMAIN"
    local cors_origins="https://$FRONTEND_DOMAIN,https://www.$FRONTEND_DOMAIN"
    local frontend_base_url="https://$FRONTEND_DOMAIN"

    # Values are double-quoted (see env_quote) so spaces/'#' in secrets survive.
    cat > "$ENV_FILE" << EOF
# Django Settings
DJANGO_SECRET_KEY=$(env_quote "$DJANGO_SECRET_KEY")

# Public site config
ALLOWED_HOSTS=$(env_quote "$allowed_hosts")
CSRF_TRUSTED_ORIGINS=$(env_quote "$csrf_origins")
CORS_ALLOWED_ORIGINS=$(env_quote "$cors_origins")
CORS_ALLOW_CREDENTIALS=$(env_quote "True")
FRONTEND_BASE_URL=$(env_quote "$frontend_base_url")
SECURE_SSL_REDIRECT=$(env_quote "False")
ADMIN_IP_ALLOWLIST=$(env_quote "$ADMIN_IP_ALLOWLIST")

# Email Configuration (Gmail SMTP; app password)
EMAIL_USER=$(env_quote "$EMAIL_USER")
EMAIL_PASS=$(env_quote "$EMAIL_PASS")

# OpenRouter API — one gateway (OpenAI-compatible) for the whole classifier
# cascade. The cascade tries a free model first and Claude only as a last resort
# (issue #393). To swap the model behind a tier without a code change, add e.g.
# OPENROUTER_MODEL_GEMMA / _OPENAI / _CLAUDE / _MISTRAL here.
OPENROUTER_API_KEY=$(env_quote "$OPENROUTER_API_KEY")

# AWS Configuration
AWS_ACCESS_KEY_ID=$(env_quote "$AWS_ACCESS_KEY_ID")
AWS_SECRET_ACCESS_KEY=$(env_quote "$AWS_SECRET_ACCESS_KEY")
AWS_REGION=$(env_quote "$AWS_REGION")
AWS_STORAGE_BUCKET_NAME=$(env_quote "$AWS_STORAGE_BUCKET_NAME")
AWS_COMPRESSED_STORAGE_BUCKET_NAME=$(env_quote "$AWS_COMPRESSED_STORAGE_BUCKET_NAME")

# Database Configuration
DATABASE_NAME=$(env_quote "$DATABASE_NAME")
DATABASE_USER=$(env_quote "$DATABASE_USER")
DATABASE_PASSWORD=$(env_quote "$DATABASE_PASSWORD")
DATABASE_HOST=$(env_quote "$DATABASE_HOST")
DATABASE_PORT=$(env_quote "$DATABASE_PORT")
EOF

    # REDIS_URL is optional and only written when provided: its presence flips
    # the app from eager in-process classification to queue mode (settings.py:
    # CLASSIFICATION_EAGER = not bool(REDIS_URL)), which is what the
    # classification-worker service consumes. Left unset, the worker service is
    # installed but stays disabled (see setup_classification_worker_service).
    if [ -n "$REDIS_URL" ]; then
        cat >> "$ENV_FILE" << EOF

# Redis (enables queue mode + the classification worker; also used for caching/rate-limiting)
REDIS_URL=$(env_quote "$REDIS_URL")
EOF
    fi

    # Optional: without it, passkeys are refused from the Android app only
    # (issue #694, docs/authentication.md).
    if [ -n "$ANDROID_SHA256_CERT_FINGERPRINTS" ]; then
        cat >> "$ENV_FILE" << EOF

# Signing certificates of the Android app, whose passkeys are accepted
ANDROID_SHA256_CERT_FINGERPRINTS=$(env_quote "$ANDROID_SHA256_CERT_FINGERPRINTS")
EOF
    fi

    chmod 600 "$ENV_FILE"
    print_status ".env file created successfully"

    if [ -z "$ADMIN_IP_ALLOWLIST" ]; then
        print_warning "ADMIN_IP_ALLOWLIST is empty — AdminIPAllowlistMiddleware default-denies,"
        print_warning "so /admin will 404 for everyone (by design) until you set your public IP in"
        print_warning "$ENV_FILE and restart gunicorn. Re-run with --admin-ip-allowlist to set it now."
    fi
}

test_database_connection() {
    print_status "Testing database connection..."

    if PGPASSWORD=$DATABASE_PASSWORD psql -h $DATABASE_HOST -U $DATABASE_USER -d $DATABASE_NAME -c "SELECT 1;" > /dev/null 2>&1; then
        print_status "Database connection successful!"
    else
        print_error "Cannot connect to database. Please check credentials and security group."
        print_warning "Continuing anyway... fix database connection later."
    fi
}

run_django_setup() {
    print_status "Running Django migrations and collecting static files..."
    reject_shadowing_env
    cd "$BACKEND_DIR"
    source "$VENV_DIR/bin/activate"

    # No manual env loading: manage.py calls dotenv.load_dotenv(), which searches
    # upward from manage.py, finds $ENV_FILE and parses KEY="value" the same way
    # systemd does — without shell-evaluating the file (so '$' in secrets is safe).

    # Create static/media dirs at the ABSOLUTE paths settings.py pins them to
    # (STATIC_ROOT=$APP_DIR/staticfiles, MEDIA_ROOT=$APP_DIR/media) — collectstatic
    # writes to STATIC_ROOT, and nginx serves from these same paths below.
    mkdir -p "$APP_DIR/staticfiles" "$APP_DIR/media"

    # Run migrations
    python manage.py migrate --noinput || print_warning "Migration failed - check database connection"

    # Create the rate-limit cache table. Without REDIS_URL the app falls back to
    # Django's DatabaseCache (settings.py), which needs this table or every
    # rate-limited request errors at runtime. It is idempotent (skips if the
    # table exists) and a no-op when REDIS_URL is set (RedisCache defines no
    # DatabaseCache backend), so it is safe to run unconditionally.
    python manage.py createcachetable || print_warning "createcachetable failed - check database connection"

    # Collect static files
    python manage.py collectstatic --noinput

    deactivate
}

setup_gunicorn_service() {
    # WorkingDirectory below is also where gunicorn looks for its config file:
    # it auto-loads ./gunicorn.conf.py (checked in at backend/gunicorn.conf.py)
    # without any -c flag. Nothing in this unit says so, which is exactly why it
    # is worth saying here — that file is where `keepalive` is set, and a 502
    # traced to keepalive would otherwise send you looking at this ExecStart.
    #
    # Flags below still override the file, so keep host-specific wiring (--bind,
    # --workers) here and settings common to every host there.
    print_status "Setting up Gunicorn systemd service..."

    sudo tee /etc/systemd/system/gunicorn.service > /dev/null << EOF
[Unit]
Description=gunicorn daemon for $DOMAIN
After=network.target

[Service]
User=$APP_USER
Group=www-data
WorkingDirectory=$BACKEND_DIR
Environment="PATH=$VENV_DIR/bin"
EnvironmentFile=$ENV_FILE
ExecStart=$VENV_DIR/bin/gunicorn \\
          --access-logfile - \\
          --workers 3 \\
          --bind unix:$APP_DIR/gunicorn.sock \\
          $PROJECT_NAME.wsgi:application

[Install]
WantedBy=multi-user.target
EOF

    sudo systemctl daemon-reload
    sudo systemctl start gunicorn
    sudo systemctl enable gunicorn

    # Check status
    if sudo systemctl is-active --quiet gunicorn; then
        print_status "Gunicorn service started successfully"
    else
        print_error "Gunicorn failed to start. Check logs with: sudo journalctl -u gunicorn -n 50"
    fi
}

setup_classification_worker_service() {
    # Long-lived RQ worker that drains the async classification queue (issue
    # #282: posts, issue #7: profile photos). It is the counterpart to gunicorn
    # and MUST be restarted on every deploy — a worker started before a feature
    # was committed keeps a stale user_system.tasks in memory and every job it
    # picks up fails on import, silently stranding classifications (issue #399).
    #
    # It only makes sense in QUEUE MODE: the command hard-requires REDIS_URL and
    # exits non-zero without it, so Restart=always would just crash-loop. We
    # therefore always install the unit (so a later `enable --now` is one step)
    # but only enable/start it when REDIS_URL is present in .env. In eager mode
    # (no REDIS_URL) classification runs in-process and no worker is needed.
    print_status "Setting up classification worker systemd service..."

    sudo tee /etc/systemd/system/classification-worker.service > /dev/null << EOF
[Unit]
Description=RQ classification worker for $DOMAIN (async post/profile-photo moderation)
Wants=network-online.target
After=network-online.target

[Service]
User=$APP_USER
Group=www-data
WorkingDirectory=$BACKEND_DIR
Environment="PATH=$VENV_DIR/bin"
# wsgi.py does not load .env; systemd must, or the worker starts without
# REDIS_URL/DB/AWS creds and cannot reach the queue.
EnvironmentFile=$ENV_FILE
ExecStart=$VENV_DIR/bin/python manage.py classification_worker
# Long-lived: restart if it ever exits (crash, OOM, transient Redis blip).
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

    sudo systemctl daemon-reload

    # Gate enablement on REDIS_URL actually being set to a NON-EMPTY value in
    # .env (queue mode). The optional-quote + non-quote-char match rejects both
    # a missing line and an empty `REDIS_URL=""`, either of which would make the
    # worker crash-loop (the command hard-requires a non-empty REDIS_URL).
    if grep -Eq '^REDIS_URL="?[^"]' "$ENV_FILE"; then
        sudo systemctl enable --now classification-worker
        if sudo systemctl is-active --quiet classification-worker; then
            print_status "Classification worker started successfully (queue mode)"
        else
            print_error "Classification worker failed to start. Check: sudo journalctl -u classification-worker -n 50"
        fi
    else
        print_warning "REDIS_URL is not set in $ENV_FILE — the app runs in eager mode,"
        print_warning "so the classification-worker service was installed but left DISABLED."
        print_warning "To switch to queue mode: add REDIS_URL to .env, restart gunicorn, then run"
        print_warning "  sudo systemctl enable --now classification-worker"
    fi
}

setup_sweep_timer() {
    # Backstop for the async classification pipeline (issue #282/#7): re-enqueues
    # posts and profile photos stuck pending past ~15 min (worker crash, deploy,
    # Redis flush) and purges old final-rejection tombstones. The stuck threshold
    # is 15 min, so the timer runs every 15 min to match. Like cleanup-orphan-
    # images it needs the database + AWS/Redis env, so it runs on the app host.
    # It is safe in eager mode too (no stuck items accumulate; it still purges
    # tombstones), so it is enabled unconditionally.
    print_status "Setting up classification sweep systemd timer..."

    sudo tee /etc/systemd/system/sweep-classifications.service > /dev/null << EOF
[Unit]
Description=Re-enqueue stuck classifications and purge tombstones for $DOMAIN
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
User=$APP_USER
Group=www-data
WorkingDirectory=$BACKEND_DIR
Environment="PATH=$VENV_DIR/bin"
EnvironmentFile=$ENV_FILE
ExecStart=$VENV_DIR/bin/python manage.py sweep_classifications
EOF

    sudo tee /etc/systemd/system/sweep-classifications.timer > /dev/null << EOF
[Unit]
Description=Run classification sweep every 15 minutes

[Timer]
# Matches sweep_classifications' 15-minute stuck threshold.
OnCalendar=*:0/15
Persistent=true

[Install]
WantedBy=timers.target
EOF

    sudo systemctl daemon-reload
    sudo systemctl enable --now sweep-classifications.timer

    if sudo systemctl is-enabled --quiet sweep-classifications.timer; then
        print_status "Classification sweep timer enabled (every 15 min)"
    else
        print_error "Sweep timer failed to enable. Check: sudo journalctl -u sweep-classifications -n 50"
    fi
}

setup_cleanup_timer() {
    # Schedules the orphan-image S3 cleanup as a daily systemd timer. The job
    # needs both the database (to know which images live Posts still use) and
    # the AWS credentials, so it runs on the app host with the same env as
    # gunicorn rather than from CI, which cannot reach the private database.
    print_status "Setting up orphan-image cleanup systemd timer..."

    sudo tee /etc/systemd/system/cleanup-orphan-images.service > /dev/null << EOF
[Unit]
Description=Delete orphaned post images from S3 for $DOMAIN
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
User=$APP_USER
Group=www-data
WorkingDirectory=$BACKEND_DIR
Environment="PATH=$VENV_DIR/bin"
EnvironmentFile=$ENV_FILE
ExecStart=$VENV_DIR/bin/python manage.py cleanup_orphan_images
EOF

    sudo tee /etc/systemd/system/cleanup-orphan-images.timer > /dev/null << EOF
[Unit]
Description=Run orphan-image cleanup daily

[Timer]
OnCalendar=daily
Persistent=true

[Install]
WantedBy=timers.target
EOF

    sudo systemctl daemon-reload
    sudo systemctl enable --now cleanup-orphan-images.timer

    if sudo systemctl is-enabled --quiet cleanup-orphan-images.timer; then
        print_status "Orphan-image cleanup timer enabled (daily)"
    else
        print_error "Cleanup timer failed to enable. Check: sudo journalctl -u cleanup-orphan-images -n 50"
    fi
}

setup_nginx() {
    print_status "Configuring Nginx for the API ($DOMAIN)..."

    # Plain HTTP on :80 — the ALB/CloudFront in front terminate TLS and forward
    # here. If you run this EC2 standalone (no ALB), add TLS with:
    #   sudo certbot --nginx -d $DOMAIN
    #
    # The `map` (valid at http context — sites-enabled/* is included there) honors
    # the X-Forwarded-Proto the ALB sets for real viewers (https) and falls back to
    # nginx's own scheme when the header is absent (e.g. an ALB health check hitting
    # :80 directly). Overwriting with \$scheme, as before, made Django see every
    # request as http — breaking is_secure()/CSRF referer checks and producing
    # http:// absolute URLs behind CloudFront.
    sudo tee /etc/nginx/sites-available/$DOMAIN > /dev/null << EOF
map \$http_x_forwarded_proto \$forwarded_proto {
    default \$http_x_forwarded_proto;
    ""      \$scheme;
}

server {
    listen 80;
    server_name $DOMAIN;

    client_max_body_size 10M;

    location = /favicon.ico {
        access_log off;
        log_not_found off;
    }

    location /static/ {
        alias $APP_DIR/staticfiles/;
    }

    location /media/ {
        alias $APP_DIR/media/;
    }

    location / {
        include proxy_params;
        proxy_pass http://unix:$APP_DIR/gunicorn.sock;
        proxy_set_header X-Forwarded-Proto \$forwarded_proto;
        proxy_set_header Host \$host;
    }
}
EOF

    # Enable site, remove default
    sudo ln -sf /etc/nginx/sites-available/$DOMAIN /etc/nginx/sites-enabled/
    sudo rm -f /etc/nginx/sites-enabled/default

    sudo nginx -t
    sudo systemctl restart nginx
    sudo systemctl enable nginx

    print_status "Nginx configured successfully"
}

setup_log_rotation() {
    # Rotates the shared Django log, $BACKEND_DIR/logs/user_system.log.
    #
    # Rotation MUST happen out-of-process (issue #484). Every backend process —
    # 3 gunicorn workers, the classification worker, and each oneshot sweep /
    # cleanup run — has that one file open. When each process rotated it itself
    # (settings.py used to configure a TimedRotatingFileHandler), the first one
    # past midnight renamed the file and the rest took logging's "Already rolled
    # over" early return and kept writing to the renamed file forever, so only
    # the short-lived sweep process — which reopens the path on every run — still
    # landed in the live log. settings.py now uses WatchedFileHandler, which
    # reopens the path whenever the inode changes, and logrotate does the
    # renaming for everyone at once.
    #
    # `create` (not `copytruncate`) is required: copytruncate reuses the inode,
    # so WatchedFileHandler's inode check would never fire. `su` lets logrotate
    # rename inside a directory owned by $APP_USER rather than root. rotate 7
    # matches the retention the old in-process handler had (backupCount=7).
    print_status "Setting up log rotation..."

    sudo tee /etc/logrotate.d/smiling-social-django > /dev/null << EOF
$BACKEND_DIR/logs/user_system.log {
    daily
    missingok
    rotate 7
    compress
    delaycompress
    notifempty
    su $APP_USER www-data
    create 0640 $APP_USER www-data
}
EOF

    # Supersedes the old config, which globbed $APP_DIR/*.log — a path nothing
    # ever wrote to (gunicorn logs to journald, Django logs a directory deeper),
    # so it rotated nothing. Remove it so the two do not both claim the log.
    sudo rm -f /etc/logrotate.d/gunicorn

    # Validate rather than assume. A rejected config makes logrotate skip the
    # file and the log grows without bound, with no symptom until the disk fills.
    #
    # Non-fatal, like every other verification in this script (gunicorn, the
    # worker, both timers all report and continue) — aborting provisioning at the
    # second-to-last step over a rotation config would leave the host in a worse
    # state than finishing it. The flag carries the failure to print_summary so
    # the operator still sees it after the run scrolls by.
    if sudo logrotate --debug /etc/logrotate.d/smiling-social-django > /dev/null 2>&1; then
        print_status "Log rotation configured for $BACKEND_DIR/logs/user_system.log"
    else
        LOGROTATE_CONFIG_VALID=false
        print_error "logrotate rejected /etc/logrotate.d/smiling-social-django. Check:"
        print_error "  sudo logrotate --debug /etc/logrotate.d/smiling-social-django"
    fi

    # A valid config is only half of it — something has to fire it, and a config
    # nothing runs rotates nothing while looking exactly like success.
    #
    # Accept either scheduler the Debian family uses. Modern Ubuntu ships
    # logrotate.timer; older images (20.04 and back) have no such unit and run
    # /etc/cron.daily/logrotate instead. Testing only for the timer would print
    # ACTION REQUIRED on a cron-driven host whose rotation is working perfectly,
    # and a warning that cries wolf is worse than no warning at all.
    if systemctl is-enabled --quiet logrotate.timer 2>/dev/null; then
        print_status "Rotation scheduled by logrotate.timer"
    elif [ -x /etc/cron.daily/logrotate ]; then
        print_status "Rotation scheduled by /etc/cron.daily/logrotate"
    else
        LOGROTATE_CONFIG_VALID=false
        print_error "Nothing schedules logrotate (no enabled logrotate.timer, no"
        print_error "/etc/cron.daily/logrotate), so the config above would never fire. Try:"
        print_error "  sudo systemctl enable --now logrotate.timer"
    fi
}

install_health_check_script() {
    print_status "Installing health check script..."
    # Reuse the repo's status_check.sh rather than duplicating it.
    if [ -f "$BACKEND_DIR/tools/status_check.sh" ]; then
        cp "$BACKEND_DIR/tools/status_check.sh" ~/status_check.sh
        chmod +x ~/status_check.sh
        # Record this host's paths beside the script, which reads them on every
        # run. A separate file, so ~/update-app.sh can keep replacing the script
        # on each deploy without losing --venv-dir / --env-file.
        printf 'SAVED_VENV_DIR=%q\nSAVED_ENV_FILE=%q\n' "$VENV_DIR" "$ENV_FILE" > ~/.status_check_paths
        print_status "Health check script installed at ~/status_check.sh"
    else
        print_warning "status_check.sh not found in repo; skipping."
    fi
}

set_permissions() {
    print_status "Setting correct permissions..."
    sudo chown -R $APP_USER:www-data "$APP_DIR"
    sudo chmod -R 755 "$APP_DIR"
    sudo chmod 660 "$APP_DIR/gunicorn.sock" 2>/dev/null || true
    # Re-assert 600 on the secrets file — the recursive chmod above would have
    # made it world-readable.
    sudo chmod 600 "$ENV_FILE"
    # Same for the request log, which carries usernames and endpoint payloads:
    # match the 0640 the logrotate config above recreates it with, so the
    # permissions do not silently loosen between rotations.
    sudo chmod 0640 "$BACKEND_DIR/logs/user_system.log" 2>/dev/null || true
}

create_update_script() {
    print_status "Creating update/deployment script..."

    cat > ~/update-app.sh << EOF
#!/bin/bash
set -e

echo "Updating API..."

# Pull latest code
cd $REPO_DIR
git pull origin main

# Backend
cd $BACKEND_DIR
source $VENV_DIR/bin/activate
pip install -r requirements.txt

# manage.py finds $ENV_FILE via python-dotenv (no shell 'source' of secrets).
python manage.py migrate --noinput
# Idempotent; needed for eager-mode (no REDIS_URL) DatabaseCache rate limiting,
# a no-op under Redis. Cheap insurance in case the cache backend changes.
python manage.py createcachetable
python manage.py collectstatic --noinput
deactivate

# Restart ALL long-lived processes so none keeps running the pre-pull code.
# gunicorn AND the classification worker are both long-lived and cache the
# imported source in memory: a worker not restarted after a deploy keeps a
# stale user_system.tasks and every new-feature job fails on import, silently
# stranding classifications (issue #399). The sweep/cleanup timers run oneshot
# services that re-exec the new code on their next fire, but reload the units in
# case their definitions changed.
#
# daemon-reload FIRST, so the restarts below pick up any changed unit files.
sudo systemctl daemon-reload
sudo systemctl restart gunicorn
# The worker only exists in queue mode; restart it only if it is enabled, so an
# eager-mode host (no REDIS_URL) doesn't error on a disabled unit.
if systemctl is-enabled --quiet classification-worker 2>/dev/null; then
    sudo systemctl restart classification-worker
fi
sudo systemctl restart sweep-classifications.timer cleanup-orphan-images.timer
sudo systemctl reload nginx

# Last, so a problem here can never stop the restarts above.
install -m 755 $BACKEND_DIR/tools/status_check.sh ~/status_check.sh

echo "API updated successfully!"
EOF

    chmod +x ~/update-app.sh
    print_status "Update script created at ~/update-app.sh"
}

print_summary() {
    echo ""
    echo "========================================================================="
    echo -e "${GREEN}Setup Complete!${NC}"
    echo "========================================================================="
    echo ""
    echo "API host: $DOMAIN  (public via CloudFront -> ALB -> this nginx:80 -> gunicorn)"
    echo ""
    echo "The WEBSITE ($FRONTEND_DOMAIN) is served separately from S3 + CloudFront."
    echo "Publish it with: website/deploy-web.sh"
    echo ""
    echo "Useful Commands:"
    echo "  - Check server status: ~/status_check.sh"
    echo "  - Update application: ~/update-app.sh  (restarts gunicorn AND the worker)"
    echo "  - View Gunicorn logs: sudo journalctl -u gunicorn -f"
    echo "  - View classification worker logs: sudo journalctl -u classification-worker -f"
    echo "  - View Nginx logs: sudo tail -f /var/log/nginx/error.log"
    echo "  - View the shared Django log: tail -f $BACKEND_DIR/logs/user_system.log"
    echo ""
    if [ "$LOGROTATE_CONFIG_VALID" != true ]; then
        echo -e "${RED}ACTION REQUIRED:${NC} log rotation is not working (see the errors above), so"
        echo "      $BACKEND_DIR/logs/user_system.log will NOT be rotated and will grow"
        echo "      until it fills the disk. Every backend process shares that one file and"
        echo "      none of them rotates it (see the Backend logs section of docs/deployment.md)."
        echo "      Diagnose with:"
        echo "        sudo logrotate --debug /etc/logrotate.d/smiling-social-django"
        echo "        systemctl status logrotate.timer   # or: ls -l /etc/cron.daily/logrotate"
        echo ""
    fi
    if ! grep -Eq '^REDIS_URL="?[^"]' "$ENV_FILE"; then
        echo -e "${YELLOW}NOTE:${NC} REDIS_URL is unset — running in eager mode (classification on the"
        echo "      request path, and rate limiting via the DatabaseCache 'rate_limit_cache'"
        echo "      table, which this setup already created). For production set REDIS_URL in"
        echo "      $ENV_FILE and run"
        echo "      'sudo systemctl enable --now classification-worker' to switch to queue mode."
        echo ""
    fi
    echo "Next Steps:"
    echo "  1. Confirm the ALB target group points at this instance on :80 and is healthy."
    echo "  2. Create Django superuser:"
    echo "       cd $BACKEND_DIR && source $VENV_DIR/bin/activate && python manage.py createsuperuser"
    echo "  3. Register a test user via the website and click the verification email link."
    echo ""
    echo "========================================================================="
}

refresh_scripts() {
    # Refuse rather than write an update script that would fail partway through a
    # deploy: both of these are what the generated script depends on.
    if [ ! -x "$VENV_DIR/bin/python" ] || [ ! -f "$ENV_FILE" ]; then
        print_error "No venv at $VENV_DIR or no .env at $ENV_FILE."
        print_error "Pass --venv-dir / --env-file to match 'systemctl cat gunicorn'."
        exit 1
    fi
    reject_shadowing_env

    install_health_check_script
    create_update_script
}

###############################################################################
# Main Execution
###############################################################################

main() {
    # `clear` can exit non-zero when $TERM is unset (cloud-init/SSM provisioning),
    # which would abort under `set -e`; ignore its failure.
    clear 2>/dev/null || true
    echo "========================================================================="
    echo "EC2 Setup Script for the Django API (api.smiling.social)"
    echo "========================================================================="
    echo ""

    parse_arguments "$@"

    check_root

    if [ "$REFRESH_SCRIPTS_ONLY" = true ]; then
        refresh_scripts
        return 0
    fi

    echo ""
    print_status "Starting setup process..."
    print_status "API domain: $DOMAIN"
    print_status "Website (CORS/CSRF origin): $FRONTEND_DOMAIN"
    print_status "Database: $DATABASE_HOST"
    print_status "Git Repo: $GIT_REPO"
    echo ""

    update_system
    install_dependencies
    setup_firewall
    clone_repository
    setup_python_environment
    create_env_file
    test_database_connection
    run_django_setup
    setup_gunicorn_service
    setup_classification_worker_service
    setup_sweep_timer
    setup_cleanup_timer
    setup_nginx
    setup_log_rotation
    install_health_check_script
    create_update_script
    set_permissions

    print_summary
}

# Run main function with all arguments
main "$@"
