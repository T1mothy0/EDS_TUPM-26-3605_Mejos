"""Flask entry point for the IND-03 research application.

Built on the Activity 10 foundation: Flask, Jinja2, Flask-WTF,
Flask-SQLAlchemy, Flask-Login and werkzeug password hashing.
The data work is in analysis.py. This file only handles pages and sign-in.
"""
import os
import secrets
import threading

from flask import (Flask, render_template, redirect, url_for, request, flash, abort, send_from_directory)
from flask_login import (LoginManager, login_user, login_required, logout_user, current_user)
from flask_wtf.csrf import CSRFProtect, CSRFError
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash, check_password_hash

import analysis
import config
from forms import RegisterForm, LoginForm
from models import db, User

# Step 1: Initialize Flask app with instance-relative config
app = Flask(__name__, instance_relative_config=True)
os.makedirs(app.instance_path, exist_ok=True)


def get_secret_key():
    """Read the secret key from the environment, or from a local file.

    The key is NOT written in the source code. If no key exists yet, a random
    one is made once and saved in instance/secret_key.txt (not committed).
    """
    key = os.environ.get('SECRET_KEY')
    if key:
        return key
    key_file = os.path.join(app.instance_path, 'secret_key.txt')
    if os.path.exists(key_file):
        with open(key_file) as handle:
            return handle.read().strip()
    key = secrets.token_hex(32)
    with open(key_file, 'w') as handle:
        handle.write(key)
    return key


# Step 2: Configuration settings
app.config['SECRET_KEY'] = get_secret_key()
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + os.path.join(
    app.instance_path, 'app.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

# Step 3: Initialize database, CSRF protection and login manager
db.init_app(app)
csrf = CSRFProtect(app)  # every POST form needs a CSRF token
login_manager = LoginManager(app)
login_manager.login_view = 'login'  # redirect to Sign In if not signed in
login_manager.login_message = 'Please sign in to open that page.'
login_manager.login_message_category = 'error'

analysis_lock = threading.Lock()  # only one analysis run at a time

# Create the (empty) accounts database if it does not exist yet.
with app.app_context():
    db.create_all()


@app.after_request
def no_page_cache(response):
    """Stop the browser from showing old protected pages after sign out."""
    if response.mimetype == 'text/html':
        response.headers['Cache-Control'] = 'no-store'
    return response


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


@app.context_processor
def project_info():
    """Values every template can use."""
    return {'project_title': config.PROJECT_TITLE,
            'topic_id': config.TOPIC_ID,
            'student_number': config.STUDENT_NUMBER}


# ----------------------------------------------------------------------
# Public pages
# ----------------------------------------------------------------------
@app.route('/')
def home():
    return render_template('home.html', dataset_name=config.DATASET_NAME)


@app.route('/about')
def about():
    return render_template('about.html',
                           dataset_name=config.DATASET_NAME,
                           dataset_url=config.DATASET_URL,
                           license=config.DATASET_LICENSE,
                           facilities=config.FILTER_FACILITIES,
                           start=config.FILTER_START,
                           end=config.FILTER_END,
                           max_lag=config.MAX_PAIR_LAG_DAYS)


@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    form = RegisterForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        if User.query.filter_by(email=email).first():
            flash('That email is already registered. Please sign in.', 'error')
            return render_template('register.html', form=form)
        hashed_pw = generate_password_hash(form.password.data)
        db.session.add(User(email=email, password=hashed_pw))
        try:
            db.session.commit()
        except IntegrityError:  # two sign-ups at the same time
            db.session.rollback()
            flash('That email is already registered. Please sign in.', 'error')
            return render_template('register.html', form=form)
        flash('Registration successful! You can sign in now.', 'success')
        return redirect(url_for('login'))
    return render_template('register.html', form=form)


@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    form = LoginForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        user = User.query.filter_by(email=email).first()
        if user and check_password_hash(user.password, form.password.data):
            login_user(user)
            flash('Signed in successfully.', 'success')
            return redirect(url_for('dashboard'))
        flash('Invalid email or password.', 'error')
    return render_template('login.html', form=form)


@app.route('/logout', methods=['POST'])
@login_required
def logout():
    """End the session, then show the animated Sign Out confirmation page."""
    logout_user()
    return render_template('signed_out.html')


# ----------------------------------------------------------------------
# Protected research pages
# ----------------------------------------------------------------------
@app.route('/dashboard')
@login_required
def dashboard():
    saved = analysis.load_saved_results()
    if saved is None:
        return render_template('dashboard.html', ready=False,
                               facilities=config.FILTER_FACILITIES,
                               start=config.FILTER_START,
                               end=config.FILTER_END,
                               dataset_name=config.DATASET_NAME)
    return render_template('dashboard.html', ready=True, saved=saved,
                           facilities=config.FILTER_FACILITIES,
                           start=config.FILTER_START, end=config.FILTER_END,
                           dataset_name=config.DATASET_NAME,
                           dataset_url=config.DATASET_URL)


@app.route('/dataset')
@login_required
def dataset():
    saved = analysis.load_saved_results()
    clean_cols, clean_rows = analysis.read_preview(config.CLEAN_FILE, 15)
    pair_cols, pair_rows = analysis.read_preview(
        os.path.join(config.OUT_TABLES, 'pairs.csv'), 20)
    return render_template('dataset.html', saved=saved,
                           log=analysis.read_log(),
                           clean_cols=clean_cols, clean_rows=clean_rows,
                           pair_cols=pair_cols, pair_rows=pair_rows,
                           facilities=config.FILTER_FACILITIES,
                           start=config.FILTER_START, end=config.FILTER_END,
                           max_lag=config.MAX_PAIR_LAG_DAYS)


@app.route('/run-analysis', methods=['POST'])
@login_required
def run_analysis_view():
    """Run the data pipeline again and show readable feedback."""
    if not analysis_lock.acquire(blocking=False):
        flash('An analysis is already running. Please wait a moment.', 'error')
        return redirect(url_for('dashboard'))
    try:
        result = analysis.run_analysis()
        flash('Analysis finished in %.1f seconds: %d pairs analysed.'
              % (result['timing']['total'], result['stats']['n_pairs']),
              'success')
    except analysis.PipelineError as error:
        flash('Analysis problem: ' + str(error), 'error')
    except (OSError, ValueError, KeyError) as error:
        flash('Analysis stopped because of a data or file problem: '
              + str(error), 'error')
    finally:
        analysis_lock.release()
    return redirect(url_for('dashboard'))


# Research output files are served only to signed-in users.
# (The public static folder holds only CSS and images.)
OUTPUT_FOLDERS = {
    'graphs': config.OUT_STATIC,
    'animations': config.OUT_ANIM,
    'tables': config.OUT_TABLES,
}


@app.route('/research-files/<folder>/<path:filename>')
@login_required
def research_file(folder, filename):
    if folder not in OUTPUT_FOLDERS:
        abort(404)
    return send_from_directory(OUTPUT_FOLDERS[folder], filename)


# ----------------------------------------------------------------------
# Friendly error pages (no exception page is shown to the user)
# ----------------------------------------------------------------------
@app.errorhandler(404)
def page_not_found(e):
    return render_template('error.html', code=404, title='Page Not Found',
                           message="The page you're looking for doesn't exist."), 404


@app.errorhandler(405)
def method_not_allowed(e):
    return render_template('error.html', code=405, title='Not Allowed',
                           message='This address cannot be opened this way. '
                                   'Use the buttons on the pages.'), 405


@app.errorhandler(CSRFError)
def csrf_error(e):
    return render_template('error.html', code=400, title='Session Expired',
                           message='Your form expired or is not valid. '
                                   'Please go back, reload the page and try again.'), 400


@app.errorhandler(500)
def server_error(e):
    return render_template('error.html', code=500, title='Something Went Wrong',
                           message='The server had a problem. Please try again.'), 500


# Step 4: Run the application
if __name__ == '__main__':
    app.run(debug=False)
