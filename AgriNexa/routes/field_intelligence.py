"""Isolated Smart Field Intelligence endpoints."""
from datetime import date, datetime
from functools import wraps
import io
import os
import uuid

from flask import Blueprint, current_app, jsonify, redirect, render_template, request, session, url_for
from werkzeug.utils import secure_filename

from extensions import db
from models import Farmer, FieldInspection
from services.crop_analyzer import CROP_PROFILES, analyze_crop_image

field_intelligence_bp = Blueprint('field_intelligence', __name__)
ALLOWED_EXTENSIONS = {'jpg', 'jpeg', 'png', 'webp'}


def farmer_required(api=False):
    def decorator(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            if 'farmer_id_verified' not in session:
                return (jsonify({'error': 'Farmer login required'}), 401) if api else redirect(url_for('auth.login'))
            return fn(*args, **kwargs)
        return wrapped
    return decorator


@field_intelligence_bp.get('/farmer/field-intelligence')
@farmer_required()
def dashboard():
    inspections = FieldInspection.query.filter_by(farmer_id=session['farmer_id_verified']).order_by(FieldInspection.created_at.desc()).limit(12).all()
    farmer = Farmer.query.filter_by(id=session['farmer_id_verified']).first()
    return render_template(
        'farmer_field_monitoring.html',
        inspections=inspections,
        crops=list(CROP_PROFILES),
        farmer=farmer,
    )


@field_intelligence_bp.post('/farmer/field-intelligence/analyze')
@farmer_required(api=True)
def analyze():
    image = request.files.get('crop_photo')
    crop_name = (request.form.get('crop_name') or '').strip().title()
    field_section = (request.form.get('field_section') or '').strip()
    date_text = (request.form.get('inspection_date') or '').strip()
    if not image or not image.filename:
        return jsonify({'error': 'Please upload a crop image'}), 400
    if crop_name not in CROP_PROFILES or not field_section:
        return jsonify({'error': 'Crop and field section are required'}), 400
    extension = image.filename.rsplit('.', 1)[-1].lower() if '.' in image.filename else ''
    if extension not in ALLOWED_EXTENSIONS:
        return jsonify({'error': 'Only JPEG, PNG and WebP images are supported'}), 400
    try:
        inspection_date = datetime.strptime(date_text, '%Y-%m-%d').date() if date_text else date.today()
    except ValueError:
        return jsonify({'error': 'Invalid inspection date'}), 400

    image_bytes = image.read()
    if not image_bytes or len(image_bytes) > 8 * 1024 * 1024:
        return jsonify({'error': 'Image must be between 1 byte and 8 MB'}), 400
    metadata = {'size_bytes': len(image_bytes), 'extension': extension}
    try:
        from PIL import Image
        with Image.open(io.BytesIO(image_bytes)) as decoded:
            decoded.verify()
        with Image.open(io.BytesIO(image_bytes)) as decoded:
            metadata.update({'width': decoded.width, 'height': decoded.height, 'format': decoded.format})
    except Exception:
        return jsonify({'error': 'The uploaded file is not a valid image'}), 400

    safe_stem = secure_filename(image.filename.rsplit('.', 1)[0])[:60] or 'field'
    filename = f'{uuid.uuid4().hex}_{safe_stem}.{extension}'
    relative_path = os.path.join('uploads', 'field_inspections', filename).replace('\\', '/')
    target_dir = os.path.join(current_app.static_folder, 'uploads', 'field_inspections')
    target_path = os.path.join(target_dir, filename)
    os.makedirs(target_dir, exist_ok=True)

    try:
        result = analyze_crop_image(image_bytes, crop_name, metadata)
        with open(target_path, 'wb') as saved_image:
            saved_image.write(image_bytes)
        inspection = FieldInspection(
            farmer_id=session['farmer_id_verified'], crop_name=crop_name,
            field_section=field_section, inspection_date=inspection_date,
            disease_name=result['disease_name'], severity_pct=result['severity_pct'],
            confidence_pct=result['confidence_pct'], treatment_summary=result['treatment_summary'],
            stress_factors=result['stress_factors'], photo_path=relative_path,
            treatment_cost=result['treatment_cost'], baseline_yield_qtl=result['baseline_yield_qtl'],
            adjusted_yield_qtl=result['adjusted_yield_qtl'], treated_yield_qtl=result['treated_yield_qtl'])
        db.session.add(inspection)
        db.session.commit()
        payload = inspection.to_dict()
        payload.update({'severity_label': result['severity_label'], 'preventive_practices': result['preventive_practices'], 'msp_per_qtl': result['msp_per_qtl'], 'engine': result['engine']})
        session['latest_field_diagnosis'] = payload
        return jsonify({'success': True, 'diagnosis': payload}), 201
    except Exception as exc:
        db.session.rollback()
        if os.path.exists(target_path):
            os.remove(target_path)
        current_app.logger.exception('Field intelligence analysis failed')
        return jsonify({'error': f'Unable to complete diagnosis: {exc}'}), 500


@field_intelligence_bp.get('/farmer/field-intelligence/history')
@farmer_required(api=True)
def history():
    rows = FieldInspection.query.filter_by(farmer_id=session['farmer_id_verified']).order_by(FieldInspection.created_at.desc()).limit(50).all()
    return jsonify({'inspections': [row.to_dict() for row in rows]})
