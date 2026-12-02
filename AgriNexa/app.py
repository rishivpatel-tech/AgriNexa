import sys
if hasattr(sys.stdout, 'reconfigure'):
    try:
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    except Exception:
        pass

# CRITICAL: Monkey-patch eventlet BEFORE all other imports (including Flask)
eventlet_available = False
try:
    import eventlet
    eventlet.monkey_patch()
    print("[INIT] [OK] Eventlet monkey-patched successfully")
    eventlet_available = True
except (ImportError, AttributeError):
    # eventlet not available or incompatible with Python version (3.10+)
    print("[INIT] [INFO] Eventlet not available - using threading mode")
    eventlet_available = False

from datetime import datetime
from flask import Flask, render_template, send_from_directory, url_for, redirect, session, request, g, jsonify
from flask_cors import CORS
import os
from dotenv import load_dotenv
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.executors.pool import ThreadPoolExecutor
import requests
import logging
import secrets

from extensions import db, socketio
from flask_migrate import Migrate  # ✅ Added
from models import *  # ✅ Import main models
from models_marketplace_keep import *
from translations import (
    t, get_translation, get_supported_languages,
    get_client_translations, DEFAULT_LANGUAGE, SUPPORTED_LANGUAGES
)

load_dotenv()

APP_ENV = os.getenv('FLASK_ENV', 'development').strip().lower()
IS_PRODUCTION = APP_ENV == 'production'
origin_config = os.getenv('ALLOWED_ORIGINS', '')
if origin_config:
    allowed_origins = [origin.strip() for origin in origin_config.split(',') if origin.strip()]
elif IS_PRODUCTION:
    allowed_origins = []  # Same-origin requests remain available without CORS headers.
else:
    allowed_origins = ['http://127.0.0.1:5000', 'http://localhost:5000']

app = Flask(__name__, template_folder='templates', static_folder='static')
CORS(app, resources={r'/api/*': {'origins': allowed_origins}}, supports_credentials=True)

# Initialize SocketIO with Flask app
# Use proper WSGIServer configuration for WebSocket handling
socketio.init_app(
    app,
    cors_allowed_origins=allowed_origins or None,
    async_mode='eventlet' if eventlet_available else 'threading',
)

# ----------------------- BACKGROUND SCHEDULER (Keep Render App Active) -----------------------
scheduler = BackgroundScheduler()

# Configure scheduler with thread pool to avoid blocking WebSocket
scheduler_config = {
    'apscheduler.executors.default': {
        'type': 'threadpool',
        'max_workers': 1
    },
    'apscheduler.job_defaults.coalesce': True,
    'apscheduler.job_defaults.max_instances': 1,
}
scheduler.configure(scheduler_config)

def ping_app():
    """Ping the app to keep it active on Render."""
    try:
        # Get the app URL from environment or use localhost for development
        app_url = os.getenv('APP_URL', 'http://localhost:5000')
        response = requests.get(f'{app_url}/ping', timeout=5)
        if response.status_code == 200:
            print(f"[SCHEDULER] [OK] Pinged app at {datetime.utcnow().isoformat()}")
        else:
            print(f"[SCHEDULER] [WARN] Ping returned status {response.status_code}")
    except Exception as e:
        print(f"[SCHEDULER] [WARN] Failed to ping app: {str(e)}")

# Add the ping job - runs every 4 minutes
try:
    scheduler.add_job(ping_app, 'interval', minutes=4, id='app_pinger')
except Exception:
    pass  # Job might already exist

# Start scheduler in the context of the app
def start_scheduler():
    try:
        # Check if we're in development mode first (takes precedence)
        flask_env = os.getenv('FLASK_ENV', 'production').lower()
        
        if flask_env == 'development':
            print("[SCHEDULER] [INFO] Development mode detected - scheduler disabled to avoid SocketIO conflicts")
            return
        
        # Only start scheduler on Render (production) when APP_URL is explicitly set to Render
        app_url = os.getenv('APP_URL', '')
        is_production = app_url and 'onrender.com' in app_url.lower()
        
        if not is_production:
            print("[SCHEDULER] [INFO] Production mode but APP_URL not set to Render - scheduler disabled")
            return
            
        if not scheduler.running:
            scheduler.start()
            print(f"[SCHEDULER] [OK] Background scheduler started on Render - app will stay active")
    except Exception as e:
        print(f"[SCHEDULER] [WARN] Failed to start scheduler: {str(e)}")

# ----------------------- SESSION CONFIG -----------------------
app.config['SESSION_COOKIE_SECURE'] = IS_PRODUCTION
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['PERMANENT_SESSION_LIFETIME'] = 60 * 60 * 12
# Auction creation accepts up to four sanitized images (5 MB each) plus form overhead.
app.config['MAX_CONTENT_LENGTH'] = 24 * 1024 * 1024


@app.errorhandler(413)
def request_entity_too_large(_error):
    if request.path == '/bidding/farmer/create-auction':
        return jsonify({'error': 'Upload is too large. Each image must be 5 MB or smaller.'}), 413
    return jsonify({'error': 'Request is too large'}), 413


# ----------------------- DATABASE CONFIG -----------------------
basedir = os.path.abspath(os.path.dirname(__file__))


def _find_workspace_root(app_dir):
    """Return the shared checkout root used by both local project copies."""
    current_dir = os.path.abspath(app_dir)
    while True:
        if (
            os.path.isdir(os.path.join(current_dir, 'TelhanSathi'))
            and os.path.isdir(os.path.join(current_dir, 'ORIGINAL-DUPLICATE-BACKUP'))
        ):
            return current_dir
        parent_dir = os.path.dirname(current_dir)
        if parent_dir == current_dir:
            return os.path.abspath(app_dir)
        current_dir = parent_dir


workspace_root = _find_workspace_root(basedir)
instance_dir = os.path.join(workspace_root, 'instance')
os.makedirs(instance_dir, exist_ok=True)
canonical_db_path = os.path.abspath(os.path.join(instance_dir, 'telhan_sathi.db'))
database_url = os.getenv('DATABASE_URL', '').strip()
if not database_url or database_url.startswith('sqlite:'):
    database_url = 'sqlite:///' + canonical_db_path.replace('\\', '/')

print(f"\n{'='*50}")
print(f"[DATABASE CHECK] Loading SQLite from: {canonical_db_path}")
print(f"[DATABASE CHECK] File exists on disk: {os.path.exists(canonical_db_path)}")
print(f"{'='*50}\n")

app.config['SQLALCHEMY_DATABASE_URI'] = database_url
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
configured_secret = os.getenv('SECRET_KEY')
if IS_PRODUCTION and not configured_secret:
    raise RuntimeError('SECRET_KEY must be configured when FLASK_ENV=production')
app.config['SECRET_KEY'] = configured_secret or 'telhan-sathi-local-development-only'

# Initialize the database
db.init_app(app)

# Initialize migrations
migrate = Migrate(app, db)

# Initialize database tables on app startup with better error handling
def init_db_tables():
    """Initialize database tables with extended retry logic"""
    import time
    max_retries = 10  # More retries for initial startup
    retry_count = 0
    
    while retry_count < max_retries:
        try:
            with app.app_context():
                print(f"[DB INIT] Attempt {retry_count + 1}/{max_retries}: Creating database tables...")
                db.create_all()
                print("[DB INIT] [OK] Database tables initialized successfully!")
                return True
        except Exception as e:
            retry_count += 1
            error_msg = str(e)
            if retry_count < max_retries:
                wait_time = 2 * retry_count  # 2s, 4s, 6s, ... exponential
                print(f"[DB INIT] [WARN] Connection failed: {type(e).__name__}")
                print(f"[DB INIT] Retrying in {wait_time} seconds... ({retry_count}/{max_retries})")
                time.sleep(wait_time)
            else:
                print(f"[DB INIT] [WARN] Could not connect after {max_retries} attempts")
                print(f"[DB INIT] Database will be initialized on first request")
                return False

# Execute initialization
print("[APP] Starting database initialization...")
init_db_tables()


# ----------------------- BLUEPRINTS -----------------------
from routes.auth import auth_bp
from routes.onboarding import onboarding_bp
from routes.sahayak import sahayak_bp
from routes.subsidies import subsidies_bp
from routes.admin import admin_bp
from routes.admin_auth import admin_auth_bp
from routes.admin_store import admin_store_bp
from routes.admin_schemes import admin_schemes_bp
from routes.admin_notifications import admin_notifications_bp
from routes.admin_farmers import admin_farmers_bp
from routes.notifications import notifications_bp
from routes.crop_economics import crop_economics_bp
from routes.market_prices import market_prices_bp
from routes.profit_simulator import profit_bp
from routes.field_monitoring import iot
from routes.field_intelligence import field_intelligence_bp
from routes.bidding import bidding_bp
app.register_blueprint(iot)
app.register_blueprint(field_intelligence_bp)



from routes.weather import weather_bp
from routes.redemption_store import redemption_bp
from routes.buyer_auth import buyer_auth_bp

app.register_blueprint(auth_bp)
app.register_blueprint(onboarding_bp)
app.register_blueprint(sahayak_bp)
app.register_blueprint(subsidies_bp)
app.register_blueprint(admin_bp)
app.register_blueprint(admin_auth_bp)
app.register_blueprint(admin_store_bp)
app.register_blueprint(admin_schemes_bp)
app.register_blueprint(admin_notifications_bp)
app.register_blueprint(admin_farmers_bp)
app.register_blueprint(notifications_bp)
app.register_blueprint(crop_economics_bp)
app.register_blueprint(market_prices_bp)   
app.register_blueprint(profit_bp)
app.register_blueprint(bidding_bp)


app.register_blueprint(weather_bp)
app.register_blueprint(redemption_bp)
app.register_blueprint(buyer_auth_bp)

# ----------------------- DATABASE INITIALIZATION ENDPOINT -----------------------
@app.route('/api/init-db', methods=['POST'])
def init_db_endpoint():
    """Endpoint to manually initialize database tables"""
    init_token = os.getenv('DATABASE_INIT_TOKEN')
    supplied_token = request.headers.get('X-Database-Init-Token', '')
    is_admin = bool(session.get('admin_id'))
    has_token = bool(init_token and secrets.compare_digest(supplied_token, init_token))
    if not (is_admin or has_token):
        return {'status': 'error', 'message': 'Admin authorization required'}, 403
    try:
        print("[DB INIT API] Initializing database tables...")
        db.create_all()
        inspector = db.inspect(db.engine)
        tables = inspector.get_table_names()
        print(f"[DB INIT API] [OK] Created {len(tables)} tables")
        return {
            'status': 'success',
            'message': f'Database initialized with {len(tables)} tables',
            'tables': tables
        }, 200
    except Exception as e:
        print(f"[DB INIT API] [ERROR] Error: {str(e)}")
        return {
            'status': 'error',
            'message': str(e)
        }, 500

# ----------------------- SOCKET.IO EVENT HANDLERS -----------------------
# Register Socket.IO event handlers
from routes.socketio_events import register_socketio_events
register_socketio_events(socketio)

# Global SocketIO error handler
@socketio.on_error_default
def default_error_handler(e):
    """Handle any unhandled errors in Socket.IO"""
    print(f"[SOCKETIO ERROR] Unhandled error: {type(e).__name__}: {str(e)}")
    import traceback
    traceback.print_exc()

# ----------------------- ROOT-LEVEL ESP32 ENDPOINTS -----------------------
# Import the handler function from field_monitoring
from routes.field_monitoring import handle_esp32_update

@app.route("/api/update", methods=["POST"])
@app.route("/api/push", methods=["POST"])
def root_esp32_update():
    """Root-level endpoints for ESP32 compatibility (bypasses blueprint prefix)"""
    return handle_esp32_update(request.json)

# ----------------------- ROUTES -----------------------

@app.route('/')
def home():
    """If authenticated → go to appropriate dashboard, else show landing page."""
    if 'farmer_id_verified' in session:
        return redirect(url_for('dashboard'))
    if 'buyer_id' in session:
        return redirect(url_for('buyer_auth.buyer_dashboard'))
    if 'admin_logged_in' in session:
        return redirect(url_for('admin_auth.admin_dashboard'))
    return render_template('landing.html')


@app.route('/landing')
def landing():
    """Public platform landing page."""
    return render_template('landing.html')


@app.route('/index')
def index():
    """Redirect to home / landing."""
    return redirect(url_for('home'))


@app.route('/dashboard')
def dashboard():
    """Basic placeholder dashboard."""
    if 'farmer_id_verified' not in session:
        return redirect(url_for('auth.login'))
    return render_template('dashboard.html')


# ----------------------- CORE FEATURE TOP-LEVEL ROUTES -----------------------
@app.route('/auction')
@app.route('/auctions')
def auction_redirect():
    """Direct route to auction marketplace based on user role."""
    if 'buyer_id' in session:
        return redirect(url_for('buyer_auth.buyer_dashboard'))
    return redirect(url_for('bidding.farmer_dashboard'))


@app.route('/market-prices')
@app.route('/market-prices/')
def market_prices_redirect():
    """Direct route to APMC Mandi market prices dashboard."""
    return redirect(url_for('market_prices.dashboard'))


@app.route('/crop-economics')
@app.route('/crop-economics/')
def crop_economics_redirect():
    """Direct route to crop economics dashboard."""
    return redirect(url_for('crop_economics.dashboard'))


@app.route('/profit-simulator')
@app.route('/profit-simulator/')
def profit_simulator_redirect():
    """Direct route to profit simulator."""
    return redirect(url_for('profit.simulator_page'))


@app.route('/subsidies')
@app.route('/subsidies/')
def subsidies_redirect():
    """Direct route to subsidies and government schemes list."""
    return redirect(url_for('subsidies.subsidies_list'))


@app.route('/farmer/chats')
@app.route('/farmer/chats/')
def farmer_chats_redirect():
    """Direct route to farmer chat messages."""
    return redirect(url_for('auth.farmer_chats'))


@app.route('/set_language/<lang_code>', methods=['GET', 'POST'])
def set_language(lang_code):
    """Switch language preference and safely redirect back to current page or return JSON."""
    lang_code = (lang_code or '').strip().lower()
    if lang_code in SUPPORTED_LANGUAGES:
        session['lang'] = lang_code

    if request.is_json or request.headers.get('X-Requested-With') == 'XMLHttpRequest' or 'application/json' in request.headers.get('Accept', ''):
        resp = jsonify({'status': 'success', 'language': lang_code})
        if lang_code in SUPPORTED_LANGUAGES:
            resp.set_cookie('lang', lang_code, max_age=30 * 24 * 3600, samesite='Lax')
        return resp

    referrer = request.referrer
    if not referrer or '/set_language' in referrer:
        referrer = url_for('home')

    response = redirect(referrer)
    if lang_code in SUPPORTED_LANGUAGES:
        # Cookie persists across browser sessions for 30 days
        response.set_cookie('lang', lang_code, max_age=30 * 24 * 3600, samesite='Lax')
    return response


@app.route('/api/translations/<lang_code>', methods=['GET'])
def api_translations(lang_code):
    """API endpoint for client-side JavaScript translations."""
    return get_client_translations(lang_code)


@app.route('/ping')
def ping():
    """Health check endpoint to prevent Render app from sleeping."""
    return {'status': 'ok', 'timestamp': datetime.utcnow().isoformat()}, 200


@app.route('/static/<path:filename>')
def serve_static(filename):
    """Serve static files."""
    return send_from_directory('static', filename)


@app.route('/service-worker.js')
def service_worker():
    """Serve the PWA worker from the origin root so it can cover every portal."""
    response = send_from_directory('static', 'service-worker.js')
    response.headers['Cache-Control'] = 'no-cache'
    response.headers['Service-Worker-Allowed'] = '/'
    return response


@app.context_processor
def inject_template_globals():
    """Inject translation helpers and context into all Jinja templates."""
    lang = getattr(g, 'language', DEFAULT_LANGUAGE)
    return {
        'now': datetime.utcnow,
        '_': lambda key, default=None: t(key, lang, default),
        't': lambda key, default=None: t(key, lang, default),
        'current_lang': lang,
        'supported_languages': SUPPORTED_LANGUAGES,
        'client_translations': get_client_translations(lang)
    }


@app.before_request
def set_language_context():
    """Set language context from session, cookie, or default to Hindi ('hi')."""
    lang = session.get('lang') or request.cookies.get('lang') or DEFAULT_LANGUAGE
    if lang not in SUPPORTED_LANGUAGES:
        lang = DEFAULT_LANGUAGE
    g.language = lang


@app.after_request
def apply_security_headers(response):
    """Apply browser protections without changing application behavior."""
    response.headers.setdefault('X-Content-Type-Options', 'nosniff')
    response.headers.setdefault('X-Frame-Options', 'SAMEORIGIN')
    response.headers.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
    response.headers.setdefault('Permissions-Policy', 'camera=(self), microphone=(), geolocation=(self)')
    response.headers.setdefault('Content-Type', 'text/html; charset=utf-8')
    if IS_PRODUCTION:
        response.headers.setdefault('Strict-Transport-Security', 'max-age=31536000; includeSubDomains')
    return response


@app.errorhandler(404)
def not_found_error(error):
    """User-friendly 404 page."""
    return render_template('base.html', error_title=t('not_found', g.language, 'Page Not Found'),
                           error_message='The requested page could not be found.'), 404


@app.errorhandler(500)
def internal_error(error):
    """User-friendly 500 page - do not expose stack trace to user."""
    db.session.rollback()
    return render_template('base.html', error_title=t('server_error', g.language, 'Server Error'),
                           error_message='An unexpected error occurred. Please try again later.'), 500


# ----------------------- APP RUN -----------------------
# Start the background scheduler when the app initializes
start_scheduler()

if __name__ == '__main__':
    # ❗️IMPORTANT: Do NOT use db.create_all() when using Flask-Migrate
    # Migrations now handle schema updates.
    
    # ❗️IMPORTANT: Use socketio.run() instead of app.run() for Socket.IO support
    socketio.run(
        app,
        debug=not IS_PRODUCTION,
        host=os.getenv('HOST', '127.0.0.1'),
        port=int(os.getenv('PORT', '5000')),
        allow_unsafe_werkzeug=not IS_PRODUCTION,
        use_reloader=False,
    )
