"""
Real-Time Bidding System (NILAMI) for Oilseed Harvest
Provides auction management, bidding, and transaction handling
Farmer-side functionality
"""

from flask import Blueprint, current_app, render_template, request, jsonify, session, redirect, url_for
from extensions import db
from models import Farmer, Notification
from models_marketplace_keep import Auction, Bid, CounterOffer, AuctionNotification, Buyer, Chat, ChatMessage, ChatNotification
from datetime import datetime, timedelta, date, timezone
import uuid
import os
import math
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import or_
from werkzeug.utils import secure_filename

bidding_bp = Blueprint('bidding', __name__, url_prefix='/bidding')


def _chat_unread_count(user_type, user_id):
    if user_type == 'farmer':
        return Notification.query.filter_by(
            farmer_id=user_id, is_read=False
        ).count()
    chat_count = ChatNotification.query.filter_by(
        recipient_type='buyer', recipient_id=user_id, is_read=False
    ).count()
    auction_count = AuctionNotification.query.filter_by(
        user_id=user_id, user_type='buyer', is_read=False
    ).count()
    return chat_count + auction_count


def _notify_chat_recipient(chat, sender_type, sender_name, message_text):
    """Persist and dispatch one recipient-specific chat notification."""
    recipient_type = 'buyer' if sender_type == 'farmer' else 'farmer'
    recipient_id = chat.buyer_id if recipient_type == 'buyer' else chat.farmer_id
    title = f"New Message from {sender_type.title()}"
    snippet = message_text[:40] + ('…' if len(message_text) > 40 else '')
    description = f"{sender_name}: {snippet} (Crop: {chat.crop_name})"
    action_link = (
        f"/buyer/dashboard?open_chat={chat.id}"
        if recipient_type == 'buyer'
        else f"/chats?open_chat={chat.id}"
    )

    if recipient_type == 'farmer':
        notification = Notification(
            farmer_id=recipient_id,
            title=title,
            description=description,
            notification_type='chat',
            icon='message-square',
            color='success',
            related_id=chat.id,
            related_type='chat',
            action_link=action_link,
        )
    else:
        notification = ChatNotification(
            chat_id=chat.id,
            recipient_type='buyer',
            recipient_id=recipient_id,
            title=title,
            message=description,
            action_link=action_link,
        )
    db.session.add(notification)
    db.session.flush()

    payload = {
        'notification_id': notification.id,
        'chat_id': chat.id,
        'title': title,
        'message': description,
        'action_link': action_link,
        'sender_type': sender_type,
        'sender_name': sender_name,
        'crop_name': chat.crop_name,
        'unread_count': _chat_unread_count(recipient_type, recipient_id),
    }
    return recipient_id, payload


def _dispatch_chat_notification(dispatch):
    if not dispatch:
        return
    from routes.socketio_events import emit_chat_event
    recipient_id, payload = dispatch
    emit_chat_event(recipient_id, 'chat_notification', payload)


def _utc_iso(value):
    """Serialize the application's naive-UTC database values unambiguously."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    else:
        value = value.astimezone(timezone.utc)
    return value.isoformat().replace('+00:00', 'Z')

AUCTION_UPLOAD_SUBDIR = os.path.join('static', 'uploads', 'auctions')
ALLOWED_AUCTION_CROPS = {'Mustard', 'Groundnut', 'Sunflower', 'Soybean', 'Sesame', 'Safflower', 'Tomato'}
AUCTION_CROP_NAMES = {crop.casefold(): crop for crop in ALLOWED_AUCTION_CROPS}
ALLOWED_AUCTION_QUALITIES = {'Standard', 'A', 'B', 'C'}
ALLOWED_IMAGE_FORMATS = {'JPEG': '.jpg', 'PNG': '.png', 'WEBP': '.webp'}
MAX_AUCTION_IMAGE_BYTES = 5 * 1024 * 1024
MAX_AUCTION_IMAGE_PIXELS = 25_000_000
ALLOWED_VIDEO_TYPES = {'video/webm': '.webm', 'video/mp4': '.mp4'}
MAX_AUCTION_VIDEO_BYTES = 15 * 1024 * 1024


def _required_text(form, field_name, label, max_length):
    value = str(form.get(field_name, '')).strip()
    if not value:
        raise ValueError(f'{label} is required')
    if len(value) > max_length:
        raise ValueError(f'{label} is too long')
    return value


def _positive_number(form, field_name, label, minimum=0.0):
    raw_value = str(form.get(field_name, '')).strip()
    try:
        value = float(raw_value)
    except (TypeError, ValueError):
        raise ValueError(f'{label} must be a valid number')
    if not math.isfinite(value) or value <= minimum:
        raise ValueError(f'{label} must be greater than {minimum:g}')
    return value


def _save_sanitized_auction_image(file_storage, uploads_dir):
    """Validate and rewrite an uploaded image without metadata or its original filename."""
    stream = file_storage.stream
    stream.seek(0, os.SEEK_END)
    file_size = stream.tell()
    stream.seek(0)
    if file_size <= 0:
        raise ValueError('Uploaded image is empty')
    if file_size > MAX_AUCTION_IMAGE_BYTES:
        raise ValueError('Each image must be 5 MB or smaller')

    try:
        with Image.open(stream) as probe:
            image_format = (probe.format or '').upper()
            width, height = probe.size
            probe.verify()
        if image_format not in ALLOWED_IMAGE_FORMATS:
            raise ValueError('Only JPG, PNG, and WebP images are supported')
        if width <= 0 or height <= 0 or width * height > MAX_AUCTION_IMAGE_PIXELS:
            raise ValueError('Image dimensions are not supported')

        stream.seek(0)
        with Image.open(stream) as source:
            image = ImageOps.exif_transpose(source)
            image.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
            if image_format == 'JPEG':
                image = image.convert('RGB')
            elif image.mode not in ('RGB', 'RGBA'):
                image = image.convert('RGBA' if 'transparency' in image.info else 'RGB')

            extension = ALLOWED_IMAGE_FORMATS[image_format]
            unique_filename = f'{uuid.uuid4().hex}{extension}'
            saved_path = os.path.join(uploads_dir, unique_filename)
            save_options = {'optimize': True}
            if image_format in ('JPEG', 'WEBP'):
                save_options['quality'] = 86
            image.save(saved_path, format=image_format, **save_options)
    except (UnidentifiedImageError, OSError, SyntaxError) as exc:
        raise ValueError('One of the uploaded files is not a valid image') from exc

    public_path = f'/static/uploads/auctions/{unique_filename}'
    return public_path, saved_path


def _save_auction_video(file_storage, uploads_dir, auction_id):
    """Validate and persist the optional browser-recorded verification video."""
    stream = file_storage.stream
    stream.seek(0, os.SEEK_END)
    file_size = stream.tell()
    stream.seek(0)
    if file_size <= 0:
        raise ValueError('Recorded video is empty')
    if file_size > MAX_AUCTION_VIDEO_BYTES:
        raise ValueError('Recorded video must be 15 MB or smaller')

    content_type = str(file_storage.mimetype or '').lower().split(';', 1)[0]
    extension = ALLOWED_VIDEO_TYPES.get(content_type)
    header = stream.read(16)
    stream.seek(0)
    if extension == '.webm' and not header.startswith(b'\x1aE\xdf\xa3'):
        raise ValueError('Recorded WebM video is invalid')
    if extension == '.mp4' and b'ftyp' not in header:
        raise ValueError('Recorded MP4 video is invalid')
    if extension is None:
        raise ValueError('Only WebM and MP4 recorded videos are supported')

    filename = f'{auction_id}-verification{extension}'
    saved_path = os.path.join(uploads_dir, filename)
    file_storage.save(saved_path)
    return f'/static/uploads/auctions/{filename}', saved_path


def _remove_saved_files(paths):
    for path in paths:
        try:
            if path and os.path.isfile(path):
                os.remove(path)
        except OSError:
            current_app.logger.warning('Could not remove auction upload %s', path, exc_info=True)


def _farmer_auction_payload(auction):
    """Serialize one auction consistently for the initial page and refresh API."""
    payload = auction.to_dict()
    payload['bids_count'] = len(auction.bids)
    if auction.status == 'completed' and auction.bids:
        winning_bid = max(auction.bids, key=lambda bid: bid.bid_price_per_quintal)
        payload.update({
            'winning_buyer_name': winning_bid.buyer.buyer_name if winning_bid.buyer else 'Unknown',
            'winning_company_name': (winning_bid.buyer.company_name or 'N/A') if winning_bid.buyer else 'N/A',
            'winning_buyer_email': winning_bid.buyer.email if winning_bid.buyer else 'N/A',
            'winning_buyer_phone': (winning_bid.buyer.phone or 'N/A') if winning_bid.buyer else 'N/A',
            'winning_buyer_address': (winning_bid.buyer.address or 'N/A') if winning_bid.buyer else 'N/A',
            'winning_buyer_district': (winning_bid.buyer.district or 'N/A') if winning_bid.buyer else 'N/A',
            'winning_buyer_state': (winning_bid.buyer.state or 'N/A') if winning_bid.buyer else 'N/A',
            'winning_bid_price': winning_bid.bid_price_per_quintal,
        })
    return payload


def _farmer_stats_payload(auctions):
    return {
        'total_auctions': len(auctions),
        'active_auctions': sum(auction.status == 'active' for auction in auctions),
        'completed_auctions': sum(auction.status == 'completed' for auction in auctions),
        'cancelled_auctions': sum(auction.status == 'cancelled' for auction in auctions),
        'best_price': max((auction.current_highest_bid or 0 for auction in auctions), default=0),
        'total_bids': sum(len(auction.bids) for auction in auctions),
    }


def _buyer_auction_payload(auction):
    payload = auction.to_dict()
    payload.update({
        'farmer_name': auction.farmer.name if auction.farmer else 'Unknown',
        'bids_count': len(auction.bids),
        'time_remaining': max(0, (auction.end_time - datetime.utcnow()).total_seconds()),
    })
    return payload


@bidding_bp.route('/')
@bidding_bp.route('')
@bidding_bp.route('/farmer/dashboard')
def farmer_dashboard():
    """Farmer's main bidding dashboard"""
    if 'farmer_id_verified' not in session:
        return redirect(url_for('auth.login'))
    
    farmer_id = session['farmer_id_verified']
    farmer = db.session.get(Farmer, farmer_id)
    
    if not farmer:
        return redirect(url_for('auth.login'))
    
    auctions = Auction.query.filter_by(farmer_id=farmer.id).order_by(Auction.created_at.desc()).all()
    farmer_payloads = [_farmer_auction_payload(auction) for auction in auctions]
    return render_template(
        'farmer_auction_dashboard.html',
        farmer=farmer,
        auctions=farmer_payloads,
        my_auctions=farmer_payloads,
        dashboard_stats=_farmer_stats_payload(auctions),
    )


@bidding_bp.route('/farmer/create-auction', methods=['GET', 'POST'])
def create_auction():
    """Create a new auction for oilseed harvest"""
    if 'farmer_id_verified' not in session:
        if request.method == 'POST':
            return jsonify({'error': 'Farmer session expired. Please sign in again.'}), 401
        return redirect(url_for('auth.login'))
    
    farmer_id = session['farmer_id_verified']
    farmer = db.session.get(Farmer, farmer_id)
    if not farmer:
        session.pop('farmer_id_verified', None)
        if request.method == 'POST':
            return jsonify({'error': 'Farmer account was not found. Please sign in again.'}), 401
        return redirect(url_for('auth.login'))

    if request.method == 'GET':
        return render_template('farmer_create_auction.html', farmer=farmer)

    saved_files = []
    try:
        if request.mimetype != 'multipart/form-data':
            return jsonify({'error': 'Auction creation requires multipart/form-data'}), 415

        submitted_crop_name = _required_text(request.form, 'crop_name', 'Crop type', 100)
        crop_name = AUCTION_CROP_NAMES.get(submitted_crop_name.casefold())
        if crop_name is None:
            raise ValueError('Select a supported oilseed crop')
        quantity = _positive_number(request.form, 'quantity_quintals', 'Quantity')
        base_price = _positive_number(request.form, 'base_price', 'Base price')
        minimum_increment = _positive_number(
            request.form, 'minimum_bid_increment', 'Minimum bid increment'
        )
        location = _required_text(request.form, 'location', 'Farm location', 255)
        district = _required_text(request.form, 'district', 'District', 100)
        state = str(request.form.get('state', 'Maharashtra')).strip() or 'Maharashtra'
        if len(state) > 100:
            raise ValueError('State is too long')

        quality_grade = str(request.form.get('quality_grade', 'Standard')).strip() or 'Standard'
        if quality_grade not in ALLOWED_AUCTION_QUALITIES:
            raise ValueError('Select a valid quality grade')

        try:
            duration_value = str(request.form.get('duration_hours', '24')).strip() or '24'
            duration_hours = int(duration_value)
        except (TypeError, ValueError):
            raise ValueError('Auction duration must be a whole number of hours')
        if duration_hours < 1 or duration_hours > 168:
            raise ValueError('Auction duration must be between 1 and 168 hours')

        harvest_date = None
        harvest_date_value = str(request.form.get('harvest_date', '')).strip()
        if harvest_date_value:
            try:
                harvest_date = datetime.strptime(harvest_date_value, '%Y-%m-%d').date()
            except ValueError as exc:
                raise ValueError('Harvest date must use YYYY-MM-DD format') from exc

        primary_photo = request.files.get('photo1')
        if not primary_photo or not primary_photo.filename:
            raise ValueError('Photo 1 is required')

        project_root = os.path.dirname(os.path.dirname(__file__))
        uploads_dir = os.path.join(project_root, AUCTION_UPLOAD_SUBDIR)
        os.makedirs(uploads_dir, exist_ok=True)
        photo_paths = {}
        for index in range(1, 5):
            upload = request.files.get(f'photo{index}')
            if not upload or not upload.filename:
                continue
            public_path, saved_path = _save_sanitized_auction_image(upload, uploads_dir)
            photo_paths[f'photo{index}_path'] = public_path
            saved_files.append(saved_path)

        start_time = datetime.utcnow()
        scheduled_start_value = str(request.form.get('scheduled_start_time', '')).strip()
        if scheduled_start_value:
            try:
                scheduled_local = datetime.fromisoformat(scheduled_start_value)
                timezone_offset = int(
                    str(request.form.get('timezone_offset_minutes', '0')).strip() or '0'
                )
            except (TypeError, ValueError) as exc:
                raise ValueError('Auction schedule start time is invalid') from exc
            if timezone_offset < -840 or timezone_offset > 840:
                raise ValueError('Auction schedule timezone is invalid')
            start_time = scheduled_local + timedelta(minutes=timezone_offset)
            if start_time <= datetime.utcnow():
                raise ValueError('Auction schedule start time must be in the future')

        auction_id = str(uuid.uuid4())
        live_video = request.files.get('live_video')
        if live_video and live_video.filename:
            _video_public_path, video_saved_path = _save_auction_video(
                live_video, uploads_dir, auction_id
            )
            saved_files.append(video_saved_path)

        auction = Auction(
            id=auction_id,
            farmer_id=farmer.id,
            crop_name=crop_name,
            quantity_quintals=quantity,
            quality_grade=quality_grade,
            base_price_per_quintal=base_price,
            minimum_bid_increment=minimum_increment,
            current_highest_bid=base_price,
            start_time=start_time,
            end_time=start_time + timedelta(hours=duration_hours),
            location=location,
            district=district,
            state=state,
            description=str(request.form.get('description', '')).strip()[:5000],
            harvest_date=harvest_date,
            storage_location=str(request.form.get('storage_location', '')).strip()[:255],
            status='active',
            **photo_paths,
        )
        db.session.add(auction)
        db.session.commit()
        current_app.logger.info(
            'Auction committed: id=%s farmer_id=%s status=%s',
            auction.id,
            auction.farmer_id,
            auction.status,
        )
    except ValueError as exc:
        db.session.rollback()
        _remove_saved_files(saved_files)
        return jsonify({'error': str(exc)}), 400
    except Exception:
        db.session.rollback()
        _remove_saved_files(saved_files)
        current_app.logger.exception('Auction creation failed for farmer %s', farmer_id)
        return jsonify({'error': 'Auction could not be created. Please try again.'}), 500

    auction_data = auction.to_dict()
    auction_data['farmer_name'] = farmer.name
    try:
        from routes.socketio_events import broadcast_auction_created
        broadcast_auction_created(auction_data)
    except Exception:
        current_app.logger.exception('Auction %s committed but real-time broadcast failed', auction.id)

    return jsonify({
        'success': True,
        'auction_id': auction.id,
        'auction': auction_data,
        'message': 'Auction created successfully'
    }), 201


@bidding_bp.route('/farmer/auction/<auction_id>/edit', methods=['GET', 'POST'])
def edit_auction(auction_id):
    """Edit an existing auction"""
    if 'farmer_id_verified' not in session:
        return redirect(url_for('auth.login'))
    
    farmer_id = session['farmer_id_verified']
    auction = Auction.query.get(auction_id)
    
    if not auction:
        return redirect(url_for('bidding.my_auctions'))
    
    # Check if this auction belongs to the current farmer
    if auction.farmer_id != farmer_id:
        return redirect(url_for('bidding.my_auctions'))
    
    # Only allow editing of active auctions with no bids
    if auction.status != 'active' or len(auction.bids) > 0:
        return render_template('farmer_auction_details.html', auction=auction, error='Cannot edit this auction')
    
    if request.method == 'GET':
        farmer = Farmer.query.get(farmer_id)
        return render_template('farmer_edit_auction.html', auction=auction, farmer=farmer)
    
    if request.method == 'POST':
        try:
            # Handle both FormData (with files) and JSON
            if request.is_json:
                data = request.get_json()
                photo_paths = {}
            else:
                data = request.form.to_dict()
                photo_paths = {}
                
                # Create uploads directory if it doesn't exist
                uploads_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'static', 'uploads', 'auctions')
                os.makedirs(uploads_dir, exist_ok=True)
                
                # Handle photo uploads
                for i in range(1, 5):
                    file_key = f'photo{i}'
                    if file_key in request.files:
                        file = request.files[file_key]
                        if file and file.filename != '':
                            try:
                                filename = secure_filename(file.filename)
                                unique_filename = f"{uuid.uuid4()}_{filename}"
                                filepath = os.path.join(uploads_dir, unique_filename)
                                file.save(filepath)
                                # Store relative path for database
                                photo_paths[f'photo{i}_path'] = f'/static/uploads/auctions/{unique_filename}'
                            except Exception as e:
                                print(f"Error saving photo {i}: {str(e)}")
            
            # Validate required fields
            required_fields = ['crop_name', 'quantity_quintals', 'base_price_per_quintal', 'location', 'district']
            if not all(field in data for field in required_fields):
                return jsonify({'error': 'Missing required fields'}), 400
            
            # Update auction fields
            auction.crop_name = data['crop_name']
            auction.quantity_quintals = float(data['quantity_quintals'])
            auction.quality_grade = data.get('quality_grade', 'Standard')
            auction.base_price_per_quintal = float(data['base_price_per_quintal'])
            auction.minimum_bid_increment = float(data.get('minimum_bid_increment', 50))
            auction.location = data['location']
            auction.district = data['district']
            auction.state = data.get('state', 'Maharashtra')
            auction.description = data.get('description', '')
            auction.storage_location = data.get('storage_location', '')
            
            # Update harvest_date if provided
            if data.get('harvest_date'):
                try:
                    harvest_date_str = data['harvest_date']
                    if isinstance(harvest_date_str, str):
                        auction.harvest_date = datetime.strptime(harvest_date_str, '%Y-%m-%d').date()
                    else:
                        auction.harvest_date = harvest_date_str
                except:
                    pass
            
            # Update photos if new ones are provided
            for i in range(1, 5):
                if f'photo{i}_path' in photo_paths:
                    setattr(auction, f'photo{i}_path', photo_paths[f'photo{i}_path'])
            
            # Update current highest bid if base price changed
            if auction.current_highest_bid < float(data['base_price_per_quintal']):
                auction.current_highest_bid = float(data['base_price_per_quintal'])
            
            db.session.commit()
            
            return jsonify({
                'success': True,
                'auction_id': auction.id,
                'message': 'Auction updated successfully'
            }), 200
            
        except Exception as e:
            db.session.rollback()
            return jsonify({'error': str(e)}), 500


@bidding_bp.route('/farmer/my-auctions')
def my_auctions():
    """Get farmer's auctions"""
    if 'farmer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    farmer_id = session['farmer_id_verified']
    auctions = Auction.query.filter_by(farmer_id=farmer_id).order_by(Auction.created_at.desc()).all()
    
    return jsonify({'auctions': [_farmer_auction_payload(auction) for auction in auctions]})


@bidding_bp.route('/farmer/auction/<auction_id>')
def auction_detail(auction_id):
    """Get auction details"""
    if 'farmer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    auction = Auction.query.get(auction_id)
    
    if not auction:
        return jsonify({'error': 'Auction not found'}), 404
    
    if auction.farmer_id != session['farmer_id_verified']:
        return jsonify({'error': 'Unauthorized'}), 403
    
    return jsonify({
        'id': auction.id,
        'crop_name': auction.crop_name,
        'quantity_quintals': auction.quantity_quintals,
        'quality_grade': auction.quality_grade,
        'base_price': auction.base_price_per_quintal,
        'current_highest_bid': auction.current_highest_bid,
        'minimum_bid_increment': auction.minimum_bid_increment,
        'status': auction.status,
        'location': auction.location,
        'district': auction.district,
        'state': auction.state,
        'description': auction.description,
        'harvest_date': auction.harvest_date.isoformat() if auction.harvest_date else None,
        'storage_location': auction.storage_location,
        'start_time': _utc_iso(auction.start_time),
        'end_time': _utc_iso(auction.end_time),
        'bids_count': len(auction.bids),
        'created_at': auction.created_at.isoformat()
    })


@bidding_bp.route('/farmer/auction/<auction_id>/bids')
def auction_bids(auction_id):
    """View all bids for an auction"""
    if 'farmer_id_verified' not in session:
        return redirect(url_for('auth.login'))
    
    auction = Auction.query.get(auction_id)
    
    if not auction:
        return redirect(url_for('bidding.farmer_dashboard'))
    
    if auction.farmer_id != session['farmer_id_verified']:
        return redirect(url_for('bidding.farmer_dashboard'))
    
    return render_template('farmer_auction_bids.html', auction=auction)


@bidding_bp.route('/farmer/auction/<auction_id>/details')
def auction_details_farmer(auction_id):
    """View auction details"""
    if 'farmer_id_verified' not in session:
        return redirect(url_for('auth.login'))
    
    auction = Auction.query.get(auction_id)
    
    if not auction:
        return redirect(url_for('bidding.farmer_dashboard'))
    
    if auction.farmer_id != session['farmer_id_verified']:
        return redirect(url_for('bidding.farmer_dashboard'))
    
    # For completed auctions, fetch buyer details
    buyer_details = None
    if auction.status == 'completed' and auction.bids:
        highest_bid = max(auction.bids, key=lambda b: b.bid_price_per_quintal)
        if highest_bid.buyer:
            buyer_details = {
                'buyer_name': highest_bid.buyer.buyer_name,
                'company_name': highest_bid.buyer.company_name or 'N/A',
                'email': highest_bid.buyer.email,
                'phone': highest_bid.buyer.phone or 'N/A',
                'address': highest_bid.buyer.location or 'N/A',
                'district': highest_bid.buyer.district or 'N/A',
                'state': highest_bid.buyer.state or 'N/A',
                'winning_price': highest_bid.bid_price_per_quintal
            }
    
    return render_template('farmer_auction_details.html', auction=auction, buyer_details=buyer_details)


@bidding_bp.route('/farmer/auction/<auction_id>/api/bids')
def auction_bids_api(auction_id):
    """Get all bids for an auction (API endpoint)"""
    if 'farmer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    auction = Auction.query.get(auction_id)
    
    if not auction:
        return jsonify({'error': 'Auction not found'}), 404
    
    if auction.farmer_id != session['farmer_id_verified']:
        return jsonify({'error': 'Unauthorized'}), 403
    
    bids = Bid.query.filter_by(auction_id=auction_id).order_by(Bid.bid_price_per_quintal.desc()).all()
    
    return jsonify({
        'bids': [{
            'id': b.id,
            'bid_id': b.id,
            'buyer_id': b.buyer_id,
            'buyer_name': b.buyer.buyer_name if b.buyer else 'Unknown',
            'bid_price': b.bid_price_per_quintal,
            'bid_total': b.bid_total_amount,
            'status': b.status,
            'created_at': b.created_at.isoformat()
        } for b in bids]
    })


@bidding_bp.route('/farmer/auction/<auction_id>/api')
def farmer_auction_api(auction_id):
    """Get auction details with bids (for counter offer selection)"""
    if 'farmer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    auction = Auction.query.get(auction_id)
    
    if not auction:
        return jsonify({'error': 'Auction not found'}), 404
    
    if auction.farmer_id != session['farmer_id_verified']:
        return jsonify({'error': 'Unauthorized'}), 403
    
    bids = Bid.query.filter_by(auction_id=auction_id).order_by(Bid.bid_price_per_quintal.desc()).all()
    
    return jsonify({
        'auction': {
            'id': auction.id,
            'crop_name': auction.crop_name,
            'bids': [{
                'bid_id': b.id,
                'buyer_id': b.buyer_id,
                'buyer_name': b.buyer.buyer_name if b.buyer else 'Unknown',
                'company_name': b.buyer.company_name if b.buyer else 'Unknown',
                'bid_price': b.bid_price_per_quintal,
                'bid_total': b.bid_total_amount,
                'status': b.status,
                'created_at': b.created_at.isoformat()
            } for b in bids]
        }
    })


@bidding_bp.route('/buyer/auction/<auction_id>/all-bids', methods=['GET'])
def get_all_auction_bids(auction_id):
    """Get all bids placed on an auction (for buyer to see competition)"""
    if 'buyer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    try:
        auction = Auction.query.get(auction_id)
        
        if not auction:
            return jsonify({'error': 'Auction not found'}), 404
        
        # Get all bids sorted by price descending
        bids = Bid.query.filter_by(auction_id=auction_id).order_by(
            Bid.bid_price_per_quintal.desc()
        ).all()
        
        bids_data = []
        for idx, bid in enumerate(bids, 1):
            buyer = Buyer.query.get(bid.buyer_id)
            bids_data.append({
                'rank': idx,
                'bid_id': bid.id,
                'buyer_id': bid.buyer_id,
                'buyer_name': buyer.buyer_name if buyer else 'Unknown',
                'company_name': buyer.company_name if buyer else 'Unknown',
                'bid_price': bid.bid_price_per_quintal,
                'bid_total': bid.bid_total_amount,
                'status': bid.status,
                'created_at': bid.created_at.isoformat(),
                'is_my_bid': bid.buyer_id == session['buyer_id_verified']
            })
        
        return jsonify({
            'success': True,
            'auction_id': auction_id,
            'crop_name': auction.crop_name,
            'quantity': auction.quantity_quintals,
            'total_bids': len(bids_data),
            'bids': bids_data
        }), 200
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@bidding_bp.route('/farmer/auction/<auction_id>/api/counter-offers', methods=['GET'])
def get_counter_offers(auction_id):
    """Get all counter offers sent for this auction"""
    if 'farmer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    auction = Auction.query.get(auction_id)
    
    if not auction:
        return jsonify({'error': 'Auction not found'}), 404
    
    if auction.farmer_id != session['farmer_id_verified']:
        return jsonify({'error': 'Unauthorized'}), 403
    
    counter_offers = CounterOffer.query.filter_by(auction_id=auction_id).order_by(CounterOffer.created_at.desc()).all()
    
    offers_list = []
    for co in counter_offers:
        # Get bid to fetch original bid price and buyer info
        bid = Bid.query.get(co.bid_id)
        company_name = 'Unknown'
        original_bid = 0
        
        if bid:
            original_bid = bid.bid_price_per_quintal
            if bid.buyer:
                company_name = bid.buyer.company_name or bid.buyer.buyer_name
        
        offers_list.append({
            'id': co.id,
            'bid_id': co.bid_id,
            'buyer_id': co.buyer_id,
            'company_name': company_name,
            'original_bid': original_bid,
            'counter_price': co.counter_price_per_quintal,
            'status': co.status,
            'created_at': co.created_at.isoformat()
        })
    
    return jsonify({'counter_offers': offers_list})


@bidding_bp.route('/farmer/auction/<auction_id>/accept-bid', methods=['POST'])
def accept_bid(auction_id):
    """Accept a bid and close the auction"""
    if 'farmer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    auction = Auction.query.get(auction_id)
    
    if not auction:
        return jsonify({'error': 'Auction not found'}), 404
    
    if auction.farmer_id != session['farmer_id_verified']:
        return jsonify({'error': 'Unauthorized'}), 403
    
    try:
        data = request.get_json()
        bid_id = data.get('bid_id')
        
        bid = Bid.query.get(bid_id)
        
        if not bid or bid.auction_id != auction_id:
            return jsonify({'error': 'Bid not found'}), 404
        
        # Update bid status
        bid.status = 'accepted'
        
        # Update auction status
        auction.status = 'completed'
        auction.current_highest_bid = bid.bid_price_per_quintal
        
        # Mark other bids as rejected
        for other_bid in auction.bids:
            if other_bid.id != bid_id:
                other_bid.status = 'rejected'
        
        # Create notifications
        notification = AuctionNotification(
            id=str(uuid.uuid4()),
            user_id=bid.buyer_id,
            user_type='buyer',
            auction_id=auction_id,
            notification_type='bid_accepted',
            message=f'Your bid of ₹{bid.bid_price_per_quintal}/quintal has been accepted!'
        )
        
        db.session.add(notification)
        db.session.commit()
        
        # 📢 BROADCAST BID ACCEPTANCE TO ALL CONNECTED BUYERS IN REAL-TIME
        try:
            from routes.socketio_events import broadcast_bid_accepted
            
            bid_data = {
                'auction_id': auction_id,
                'bid_id': bid_id,
                'winning_buyer_id': bid.buyer_id,
                'winning_price': bid.bid_price_per_quintal,
                'crop_name': auction.crop_name,
                'farmer_name': auction.farmer.name if auction.farmer else 'Unknown',
                'quantity': auction.quantity_quintals
            }
            broadcast_bid_accepted(bid_data)
        except Exception as e:
            print(f"❌ Error broadcasting bid acceptance: {str(e)}")
        
        return jsonify({
            'success': True,
            'message': 'Bid accepted successfully'
        }), 200
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@bidding_bp.route('/farmer/auction/<auction_id>/reject-bid', methods=['POST'])
def reject_bid(auction_id):
    """Reject a bid"""
    if 'farmer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    auction = Auction.query.get(auction_id)
    
    if not auction:
        return jsonify({'error': 'Auction not found'}), 404
    
    if auction.farmer_id != session['farmer_id_verified']:
        return jsonify({'error': 'Unauthorized'}), 403
    
    try:
        data = request.get_json()
        bid_id = data.get('bid_id')
        
        bid = Bid.query.get(bid_id)
        
        if not bid or bid.auction_id != auction_id:
            return jsonify({'error': 'Bid not found'}), 404
        
        bid.status = 'rejected'
        
        # Create notification for buyer
        notification = AuctionNotification(
            id=str(uuid.uuid4()),
            user_id=bid.buyer_id,
            user_type='buyer',
            auction_id=auction_id,
            notification_type='bid_rejected',
            message=f'Your bid of ₹{bid.bid_price_per_quintal}/quintal has been rejected.'
        )
        
        db.session.add(notification)
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'Bid rejected'
        }), 200
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@bidding_bp.route('/farmer/auction/<auction_id>/counter-offer', methods=['POST'])
def send_counter_offer(auction_id):
    """Send a counter offer to a bid"""
    if 'farmer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    auction = Auction.query.get(auction_id)
    
    if not auction:
        return jsonify({'error': 'Auction not found'}), 404
    
    if auction.farmer_id != session['farmer_id_verified']:
        return jsonify({'error': 'Unauthorized'}), 403
    
    try:
        data = request.get_json()
        bid_id = data.get('bid_id')
        counter_price = data.get('counter_price')
        
        # Validate inputs
        if not bid_id or counter_price is None:
            return jsonify({'error': 'Missing required fields: bid_id and counter_price'}), 400
        
        try:
            counter_price = float(counter_price)
        except (ValueError, TypeError):
            return jsonify({'error': 'Invalid counter price. Must be a number.'}), 400
        
        if counter_price <= 0:
            return jsonify({'error': 'Counter price must be positive'}), 400
        
        bid = Bid.query.get(bid_id)
        
        if not bid or bid.auction_id != auction_id:
            return jsonify({'error': 'Bid not found'}), 404
        
        # Create counter offer
        counter_offer = CounterOffer(
            id=str(uuid.uuid4()),
            auction_id=auction_id,
            bid_id=bid_id,
            buyer_id=bid.buyer_id,
            counter_price_per_quintal=counter_price,
            status='pending'
        )
        
        # Create notification for buyer
        notification = AuctionNotification(
            id=str(uuid.uuid4()),
            user_id=bid.buyer_id,
            user_type='buyer',
            auction_id=auction_id,
            notification_type='counter_offer',
            message=f'Farmer sent a counter offer: ₹{counter_price}/quintal'
        )
        
        db.session.add(counter_offer)
        db.session.add(notification)
        db.session.commit()
        
        # 📢 BROADCAST COUNTER OFFER TO BUYER IN REAL-TIME
        try:
            from routes.socketio_events import broadcast_counter_offer_sent
            
            co_data = {
                'auction_id': auction_id,
                'counter_offer_id': counter_offer.id,
                'bid_id': bid_id,
                'buyer_id': bid.buyer_id,
                'counter_price': counter_price,
                'farmer_name': auction.farmer.name if auction.farmer else 'Unknown',
                'crop_name': auction.crop_name,
                'quantity': auction.quantity_quintals
            }
            broadcast_counter_offer_sent(co_data)
        except Exception as e:
            print(f"❌ Error broadcasting counter offer: {str(e)}")
        
        return jsonify({
            'success': True,
            'counter_offer_id': counter_offer.id,
            'message': 'Counter offer sent'
        }), 201
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@bidding_bp.route('/farmer/auction/<auction_id>/extend', methods=['POST'])
def extend_auction(auction_id):
    """Extend auction duration"""
    if 'farmer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    auction = Auction.query.get(auction_id)
    
    if not auction:
        return jsonify({'error': 'Auction not found'}), 404
    
    if auction.farmer_id != session['farmer_id_verified']:
        return jsonify({'error': 'Unauthorized'}), 403
    
    try:
        data = request.get_json()
        additional_hours = int(data.get('additional_hours', 1))
        
        auction.end_time = auction.end_time + timedelta(hours=additional_hours)
        
        # Create notifications
        for bid in auction.bids:
            notification = AuctionNotification(
                id=str(uuid.uuid4()),
                user_id=bid.buyer_id,
                user_type='buyer',
                auction_id=auction_id,
                notification_type='auction_extended',
                message=f'Auction extended by {additional_hours} hour(s)'
            )
            db.session.add(notification)
        
        db.session.commit()
        
        # 📢 BROADCAST AUCTION EXTENSION TO ALL BUYERS IN REAL-TIME
        try:
            from routes.socketio_events import broadcast_auction_extended
            
            extend_data = {
                'auction_id': auction_id,
                'new_end_time': _utc_iso(auction.end_time),
                'additional_hours': additional_hours,
                'crop_name': auction.crop_name,
                'farmer_name': auction.farmer.name if auction.farmer else 'Unknown'
            }
            broadcast_auction_extended(extend_data)
        except Exception as e:
            print(f"❌ Error broadcasting auction extension: {str(e)}")
        
        return jsonify({
            'success': True,
            'new_end_time': _utc_iso(auction.end_time),
            'message': f'Auction extended by {additional_hours} hour(s)'
        }), 200
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@bidding_bp.route('/farmer/auction/<auction_id>/update-price', methods=['POST'])
@bidding_bp.route('/farmer/auction/<auction_id>/update-minimum', methods=['POST'])
def update_minimum_price(auction_id):
    """Update minimum bid price for auction"""
    if 'farmer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    auction = Auction.query.get(auction_id)
    
    if not auction:
        return jsonify({'error': 'Auction not found'}), 404
    
    if auction.farmer_id != session['farmer_id_verified']:
        return jsonify({'error': 'Unauthorized'}), 403
    
    try:
        data = request.get_json()
        
        # Accept both 'new_minimum_price' and 'minimum_price' keys
        new_minimum = data.get('new_minimum_price') or data.get('minimum_price')
        
        if not new_minimum:
            return jsonify({'error': 'Minimum price is required'}), 400
        
        new_minimum = float(new_minimum)
        
        if new_minimum <= 0:
            return jsonify({'error': 'Minimum price must be positive'}), 400
        
        auction.base_price_per_quintal = new_minimum
        db.session.commit()
        
        # 📢 BROADCAST AUCTION PRICE UPDATE TO ALL BUYERS IN REAL-TIME
        try:
            from routes.socketio_events import broadcast_auction_price_updated
            
            price_data = {
                'auction_id': auction_id,
                'new_minimum_price': new_minimum,
                'crop_name': auction.crop_name,
                'farmer_name': auction.farmer.name if auction.farmer else 'Unknown'
            }
            broadcast_auction_price_updated(price_data)
        except Exception as e:
            print(f"❌ Error broadcasting price update: {str(e)}")
        
        return jsonify({
            'success': True,
            'new_minimum': new_minimum,
            'message': 'Minimum price updated successfully'
        }), 200
        
    except ValueError:
        return jsonify({'error': 'Invalid price format. Please enter a valid number'}), 400
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@bidding_bp.route('/farmer/auction/<auction_id>/cancel', methods=['POST'])
def cancel_auction(auction_id):
    """Cancel an auction"""
    if 'farmer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    auction = Auction.query.get(auction_id)
    
    if not auction:
        return jsonify({'error': 'Auction not found'}), 404
    
    if auction.farmer_id != session['farmer_id_verified']:
        return jsonify({'error': 'Unauthorized'}), 403
    
    try:
        auction.status = 'cancelled'
        
        # Notify all bidders
        for bid in auction.bids:
            notification = AuctionNotification(
                id=str(uuid.uuid4()),
                user_id=bid.buyer_id,
                user_type='buyer',
                auction_id=auction_id,
                notification_type='auction_cancelled',
                message='The auction has been cancelled by the farmer'
            )
            db.session.add(notification)
        
        db.session.commit()
        
        # 📢 BROADCAST AUCTION CANCELLATION TO ALL BUYERS IN REAL-TIME
        try:
            from routes.socketio_events import broadcast_auction_cancelled
            
            cancel_data = {
                'auction_id': auction_id,
                'crop_name': auction.crop_name,
                'farmer_name': auction.farmer.name if auction.farmer else 'Unknown'
            }
            broadcast_auction_cancelled(cancel_data)
        except Exception as e:
            print(f"❌ Error broadcasting auction cancellation: {str(e)}")
        
        return jsonify({
            'success': True,
            'message': 'Auction cancelled'
        }), 200
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@bidding_bp.route('/farmer/dashboard/stats')
def farmer_stats():
    """Get farmer's bidding dashboard statistics"""
    if 'farmer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    farmer_id = session['farmer_id_verified']
    
    auctions = Auction.query.filter_by(farmer_id=farmer_id).all()
    return jsonify(_farmer_stats_payload(auctions))


# ==================== BUYER-SIDE ENDPOINTS ====================

@bidding_bp.route('/buyer/dashboard')
def buyer_dashboard():
    """Buyer's main dashboard with auctions, chats, and profile"""
    if 'buyer_id_verified' not in session:
        return redirect(url_for('buyer_auth.buyer_login'))
    
    buyer_id = session['buyer_id_verified']
    buyer = db.session.get(Buyer, buyer_id)
    
    if not buyer:
        return redirect(url_for('buyer_auth.buyer_login'))
    
    active_auctions = Auction.query.filter_by(status='active').order_by(Auction.created_at.desc()).all()
    return render_template(
        'buyer_dashboard.html',
        buyer=buyer,
        auctions=[_buyer_auction_payload(auction) for auction in active_auctions],
    )


@bidding_bp.route('/buyer/browse-auctions')
def browse_auctions():
    """Browse all active auctions - redirect to dashboard"""
    if 'buyer_id_verified' not in session:
        return redirect(url_for('buyer_auth.buyer_login'))
    
    buyer_id = session['buyer_id_verified']
    buyer = db.session.get(Buyer, buyer_id)
    active_auctions = Auction.query.filter_by(status='active').order_by(Auction.created_at.desc()).all()
    return render_template(
        'buyer_dashboard.html',
        buyer=buyer,
        auctions=[_buyer_auction_payload(auction) for auction in active_auctions],
    )


@bidding_bp.route('/buyer/auctions/api', methods=['GET'])
def get_auctions():
    """Get list of active auctions with filters"""
    if 'buyer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    try:
        buyer_id = session['buyer_id_verified']
        
        # Get filter parameters
        crop_filter = request.args.get('crop', '').strip()
        location_filter = request.args.get('location', request.args.get('district', '')).strip()
        min_price = request.args.get('min_price', type=float)
        max_price = request.args.get('max_price', type=float)
        page = request.args.get('page', 1, type=int)
        per_page = 12
        
        # Keep all live auctions visible, including auctions this buyer has
        # already bid on, so the buyer can follow and raise an existing bid.
        query = Auction.query.filter_by(status='active')
        
        if crop_filter:
            query = query.filter(Auction.crop_name.ilike(f'%{crop_filter}%'))
        
        if location_filter:
            location_pattern = f'%{location_filter}%'
            query = query.filter(or_(
                Auction.location.ilike(location_pattern),
                Auction.district.ilike(location_pattern),
                Auction.state.ilike(location_pattern),
            ))

        if min_price is not None:
            query = query.filter(Auction.base_price_per_quintal >= min_price)

        if max_price is not None:
            query = query.filter(Auction.base_price_per_quintal <= max_price)
        
        # Get total count before pagination
        total = query.count()
        
        # Apply pagination
        auctions = query.order_by(Auction.created_at.desc()).paginate(
            page=page, per_page=per_page, error_out=False
        )
        
        result = {
            'total': total,
            'page': page,
            'pages': auctions.pages,
            'auctions': []
        }
        
        result['auctions'] = [_buyer_auction_payload(auction) for auction in auctions.items]
        
        return jsonify(result), 200
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@bidding_bp.route('/buyer/auction/<auction_id>')
def auction_details(auction_id):
    """View detailed auction information - loads via dashboard"""
    if 'buyer_id_verified' not in session:
        return redirect(url_for('buyer_auth.buyer_login'))
    
    buyer_id = session['buyer_id_verified']
    buyer = Buyer.query.get(buyer_id)
    return render_template('buyer_dashboard.html', buyer=buyer, auction_id=auction_id)


@bidding_bp.route('/buyer/auction/<auction_id>/api', methods=['GET'])
def get_auction_details(auction_id):
    """Get detailed auction information"""
    if 'buyer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    try:
        auction = Auction.query.get(auction_id)
        
        if not auction:
            return jsonify({'error': 'Auction not found'}), 404
        
        farmer = Farmer.query.get(auction.farmer_id)
        buyer_id = session['buyer_id_verified']
        
        # Get buyer's bid if exists
        my_bid = Bid.query.filter_by(auction_id=auction_id, buyer_id=buyer_id).first()
        
        # Get all bids for this auction
        all_bids = Bid.query.filter_by(auction_id=auction_id).order_by(
            Bid.bid_price_per_quintal.desc()
        ).all()
        
        now = datetime.utcnow()
        time_remaining = max(0, (auction.end_time - now).total_seconds())
        
        result = {
            'id': auction.id,
            'crop_name': auction.crop_name,
            'quantity_quintals': auction.quantity_quintals,
            'quality_grade': auction.quality_grade,
            'base_price': auction.base_price_per_quintal,
            'current_highest_bid': auction.current_highest_bid,
            'minimum_bid_increment': auction.minimum_bid_increment,
            'location': auction.location,
            'district': auction.district,
            'state': auction.state,
            'description': auction.description or '',
            'harvest_date': auction.harvest_date.isoformat() if auction.harvest_date else None,
            'storage_location': auction.storage_location or '',
            'photo1_path': auction.photo1_path,
            'photo2_path': auction.photo2_path,
            'photo3_path': auction.photo3_path,
            'photo4_path': auction.photo4_path,
            'start_time': _utc_iso(auction.start_time),
            'end_time': _utc_iso(auction.end_time),
            'time_remaining': time_remaining,
            'status': auction.status,
            'farmer_name': farmer.name if farmer else 'Unknown',
            'farmer_location': farmer.district if farmer else 'Unknown',
            'bids_count': len(all_bids),
            'my_bid': {
                'bid_id': my_bid.id,
                'bid_price': my_bid.bid_price_per_quintal,
                'bid_total': my_bid.bid_total_amount,
                'status': my_bid.status,
                'created_at': my_bid.created_at.isoformat()
            } if my_bid else None,
            'top_bids': [
                {
                    'buyer_id': bid.buyer_id,
                    'bid_price': bid.bid_price_per_quintal,
                    'bid_total': bid.bid_total_amount,
                    'created_at': bid.created_at.isoformat()
                }
                for bid in all_bids[:5]
            ]
        }
        
        return jsonify(result), 200
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@bidding_bp.route('/buyer/auction/<auction_id>/place-bid', methods=['POST'])
def place_bid(auction_id):
    """Place a bid on an auction"""
    if 'buyer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    buyer_id = session['buyer_id_verified']
    
    try:
        # PostgreSQL locks this auction row until commit so two simultaneous
        # buyers cannot both be accepted as the highest bid.
        auction = Auction.query.filter_by(id=auction_id).with_for_update().first()
        
        if not auction:
            return jsonify({'error': 'Auction not found'}), 404
        
        if auction.status != 'active':
            return jsonify({'error': 'This auction is no longer active'}), 400
        
        # Check if auction has ended
        if datetime.utcnow() > auction.end_time:
            auction.status = 'closed'
            db.session.commit()
            return jsonify({'error': 'Auction has ended'}), 400
        
        data = request.get_json(silent=True) or {}
        bid_price = float(data.get('bid_price', 0))
        
        if bid_price <= 0:
            return jsonify({'error': 'Bid price must be positive'}), 400
        
        # Check if bid meets minimum requirements
        if bid_price < auction.base_price_per_quintal:
            return jsonify({'error': f'Bid must be at least ₹{auction.base_price_per_quintal}/q'}), 400
        
        current_highest = auction.current_highest_bid or auction.base_price_per_quintal
        if bid_price < current_highest:
            return jsonify({'error': f'Bid must be at least ₹{current_highest}/q'}), 400
        
        # Check minimum increment
        minimum_increment = auction.minimum_bid_increment or 0
        minimum_required = current_highest + minimum_increment
        if bid_price < minimum_required:
            return jsonify({
                'error': f'Bid must increase by at least ₹{minimum_increment}/q',
                'minimum_bid_required': minimum_required
            }), 400
        
        # Check if buyer already has a bid
        existing_bid = Bid.query.filter_by(auction_id=auction_id, buyer_id=buyer_id).first()
        
        if existing_bid:
            # Update existing bid
            existing_bid.bid_price_per_quintal = bid_price
            existing_bid.bid_total_amount = bid_price * auction.quantity_quintals
            existing_bid.updated_at = datetime.utcnow()
        else:
            # Create new bid
            bid = Bid(
                id=str(uuid.uuid4()),
                auction_id=auction_id,
                buyer_id=buyer_id,
                bid_price_per_quintal=bid_price,
                bid_total_amount=bid_price * auction.quantity_quintals,
                status='active'
            )
            db.session.add(bid)
        
        # Update auction's highest bid
        auction.current_highest_bid = bid_price
        auction.updated_at = datetime.utcnow()

        # Anti-sniping: a valid bid in the final two minutes restores a full
        # two-minute response window for other buyers.
        anti_sniping_seconds = int(os.getenv('AUCTION_ANTI_SNIPING_SECONDS', '120'))
        auction_extended = False
        if anti_sniping_seconds > 0 and auction.end_time - datetime.utcnow() <= timedelta(seconds=anti_sniping_seconds):
            auction.end_time = datetime.utcnow() + timedelta(seconds=anti_sniping_seconds)
            auction_extended = True
        
        # Create notification for farmer
        notification = AuctionNotification(
            id=str(uuid.uuid4()),
            user_id=auction.farmer_id,
            user_type='farmer',
            auction_id=auction_id,
            notification_type='new_bid',
            message=f'New bid received: ₹{bid_price}/q'
        )
        db.session.add(notification)
        
        db.session.commit()
        
        # 📢 BROADCAST BID UPDATE TO ALL CONNECTED BUYERS AND FARMER IN REAL-TIME
        try:
            from routes.socketio_events import broadcast_bid_placed
            
            # Calculate minimum bid required for next bid
            minimum_bid_increment = auction.minimum_bid_increment
            next_minimum_bid = bid_price + minimum_bid_increment
            
            bid_data = {
                'auction_id': auction_id,
                'bid_price_per_quintal': bid_price,
                'bid_total_amount': bid_price * auction.quantity_quintals,
                'buyer_count': len(auction.bids),
                'highest_bid': auction.current_highest_bid,
                'minimum_bid_increment': minimum_bid_increment,
                'minimum_bid_required': next_minimum_bid
            }
            if auction_extended:
                bid_data['auction_extended'] = True
                bid_data['new_end_time'] = _utc_iso(auction.end_time)
            broadcast_bid_placed(auction_id, bid_data)
        except Exception as e:
            print(f"❌ Error broadcasting bid: {str(e)}")
        
        return jsonify({
            'success': True,
            'message': 'Bid placed successfully',
            'bid_id': existing_bid.id if existing_bid else bid.id,
            'bid_price': bid_price,
            'bid_total': bid_price * auction.quantity_quintals,
            'auction_extended': auction_extended,
            'new_end_time': _utc_iso(auction.end_time)
        }), 201
        
    except ValueError as e:
        return jsonify({'error': 'Invalid bid price format'}), 400
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@bidding_bp.route('/buyer/counter-offers/api', methods=['GET'])
def get_buyer_counter_offers():
    """Get counter offers received by buyer"""
    if 'buyer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    buyer_id = session['buyer_id_verified']
    
    try:
        # Get all counter offers for this buyer
        counter_offers = CounterOffer.query.filter_by(buyer_id=buyer_id).all()
        
        offers_data = []
        for co in counter_offers:
            bid = Bid.query.get(co.bid_id)
            auction = Auction.query.get(co.auction_id)
            
            if auction and bid:
                offers_data.append({
                    'id': co.id,
                    'counter_offer_id': co.id,
                    'auction_id': co.auction_id,
                    'bid_id': co.bid_id,
                    'crop_name': auction.crop_name,
                    'quantity_quintals': auction.quantity_quintals,
                    'your_bid': bid.bid_price_per_quintal,
                    'counter_price': co.counter_price_per_quintal,
                    'status': co.status,
                    'created_at': co.created_at.isoformat(),
                    'farmer_name': auction.farmer.name if auction.farmer else 'Unknown',
                    'location': auction.location,
                    'district': auction.district
                })
        
        return jsonify({
            'counter_offers': offers_data,
            'total': len(offers_data)
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@bidding_bp.route('/buyer/counter-offer/<counter_offer_id>/accept', methods=['POST'])
def accept_counter_offer(counter_offer_id):
    """Accept a counter offer from farmer"""
    if 'buyer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    buyer_id = session['buyer_id_verified']
    
    try:
        counter_offer = CounterOffer.query.get(counter_offer_id)
        
        if not counter_offer:
            return jsonify({'error': 'Counter offer not found'}), 404
        
        if counter_offer.buyer_id != buyer_id:
            return jsonify({'error': 'Unauthorized'}), 403
        
        # Update counter offer status
        counter_offer.status = 'accepted'
        counter_offer.updated_at = datetime.utcnow()
        
        # Update bid with counter price
        bid = Bid.query.get(counter_offer.bid_id)
        if bid:
            bid.bid_price_per_quintal = counter_offer.counter_price_per_quintal
            bid.bid_total_amount = counter_offer.counter_price_per_quintal * bid.auction.quantity_quintals
            bid.updated_at = datetime.utcnow()
        
        # Update auction
        auction = Auction.query.get(counter_offer.auction_id)
        if auction:
            auction.current_highest_bid = counter_offer.counter_price_per_quintal
            auction.updated_at = datetime.utcnow()
        
        # Create notification for farmer
        notification = AuctionNotification(
            id=str(uuid.uuid4()),
            user_id=auction.farmer_id,
            user_type='farmer',
            auction_id=counter_offer.auction_id,
            notification_type='counter_offer_accepted',
            message=f'Buyer accepted counter offer: ₹{counter_offer.counter_price_per_quintal}/quintal'
        )
        
        db.session.add(notification)
        db.session.commit()
        
        # 📢 BROADCAST COUNTER OFFER ACCEPTANCE TO FARMER IN REAL-TIME
        try:
            from routes.socketio_events import broadcast_counter_offer_response
            
            response_data = {
                'auction_id': counter_offer.auction_id,
                'counter_offer_id': counter_offer.id,
                'bid_id': counter_offer.bid_id,
                'buyer_id': counter_offer.buyer_id,
                'status': 'accepted',
                'counter_price': counter_offer.counter_price_per_quintal,
                'crop_name': auction.crop_name if auction else 'Unknown'
            }
            broadcast_counter_offer_response(response_data)
        except Exception as e:
            print(f"❌ Error broadcasting counter offer acceptance: {str(e)}")
        
        return jsonify({
            'success': True,
            'message': 'Counter offer accepted successfully'
        }), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@bidding_bp.route('/buyer/counter-offer/<counter_offer_id>/reject', methods=['POST'])
def reject_counter_offer(counter_offer_id):
    """Reject a counter offer from farmer"""
    if 'buyer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    buyer_id = session['buyer_id_verified']
    
    try:
        counter_offer = CounterOffer.query.get(counter_offer_id)
        
        if not counter_offer:
            return jsonify({'error': 'Counter offer not found'}), 404
        
        if counter_offer.buyer_id != buyer_id:
            return jsonify({'error': 'Unauthorized'}), 403
        
        # Update counter offer status
        counter_offer.status = 'rejected'
        counter_offer.updated_at = datetime.utcnow()
        
        # Create notification for farmer
        auction = Auction.query.get(counter_offer.auction_id)
        if auction:
            notification = AuctionNotification(
                id=str(uuid.uuid4()),
                user_id=auction.farmer_id,
                user_type='farmer',
                auction_id=counter_offer.auction_id,
                notification_type='counter_offer_rejected',
                message='Buyer rejected your counter offer'
            )
            db.session.add(notification)
        
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'Counter offer rejected'
        }), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@bidding_bp.route('/buyer/my-bids')
def my_bids():
    """View buyer's bids - redirect to dashboard"""
    if 'buyer_id_verified' not in session:
        return redirect(url_for('buyer_auth.buyer_login'))
    
    buyer_id = session['buyer_id_verified']
    buyer = Buyer.query.get(buyer_id)
    return render_template('buyer_dashboard.html', buyer=buyer)


@bidding_bp.route('/buyer/bids/api', methods=['GET'])
def get_my_bids():
    """Get buyer's all bids"""
    if 'buyer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    buyer_id = session['buyer_id_verified']
    
    try:
        # Get all bids by this buyer
        bids = Bid.query.filter_by(buyer_id=buyer_id).order_by(
            Bid.created_at.desc()
        ).all()
        
        result = {
            'total_bids': len(bids),
            'bids': []
        }
        
        for bid in bids:
            auction = Auction.query.get(bid.auction_id)
            farmer = Farmer.query.get(auction.farmer_id)
            
            now = datetime.utcnow()
            auction_active = auction.status == 'active' and now < auction.end_time
            is_winning = bid.bid_price_per_quintal == auction.current_highest_bid
            
            # Determine bid status
            # Status logic:
            # - 'pending' if auction is still active and bid hasn't been accepted
            # - 'won' if bid was accepted by farmer (auction completed)
            # - 'cancelled' if auction was cancelled by farmer
            # - 'ended' if auction ended but this bid was not accepted (auction closed)
            
            if auction.status == 'cancelled':
                bid_status = 'cancelled'
            elif auction.status == 'completed':
                bid_status = 'won' if is_winning else 'ended'
            elif auction.status == 'active' and now >= auction.end_time:
                bid_status = 'ended'
            elif auction.status == 'closed':
                bid_status = 'ended'
            else:
                bid_status = 'pending'
            
            result['bids'].append({
                'bid_id': bid.id,
                'auction_id': bid.auction_id,
                'crop_name': auction.crop_name,
                'bid_price': bid.bid_price_per_quintal,
                'bid_total': bid.bid_total_amount,
                'quantity': auction.quantity_quintals,
                'highest_bid': auction.current_highest_bid,
                'base_price': auction.base_price_per_quintal,
                'minimum_bid_increment': auction.minimum_bid_increment or 0,
                'status': bid_status,
                'auction_status': auction.status,
                'is_winning': is_winning,
                'auction_active': auction_active,
                'farmer_name': farmer.name if farmer else 'Unknown',
                'farmer_phone': farmer.phone_number if farmer else None,
                'location': auction.location,
                'bid_date': bid.created_at.isoformat(),
                'auction_end': _utc_iso(auction.end_time)
            })
        
        return jsonify(result), 200
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@bidding_bp.route('/buyer/won-auctions')
def won_auctions():
    """View buyer's won auctions - redirect to dashboard"""
    if 'buyer_id_verified' not in session:
        return redirect(url_for('buyer_auth.buyer_login'))
    
    buyer_id = session['buyer_id_verified']
    buyer = Buyer.query.get(buyer_id)
    return render_template('buyer_dashboard.html', buyer=buyer)


@bidding_bp.route('/buyer/won-auctions/api', methods=['GET'])
def get_won_auctions():
    """Get buyer's completed/won auctions"""
    if 'buyer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    buyer_id = session['buyer_id_verified']
    
    try:
        # Get all auctions where this buyer has the winning bid
        won_auctions = []
        
        buyer_bids = Bid.query.filter_by(buyer_id=buyer_id).all()
        
        for bid in buyer_bids:
            auction = Auction.query.get(bid.auction_id)
            
            # Check if this bid is the highest and auction is completed
            if (bid.bid_price_per_quintal == auction.current_highest_bid and 
                auction.status == 'completed'):
                
                farmer = Farmer.query.get(auction.farmer_id)
                
                won_auctions.append({
                    'auction_id': auction.id,
                    'crop_name': auction.crop_name,
                    'quantity': auction.quantity_quintals,
                    'winning_price': bid.bid_price_per_quintal,
                    'total_amount': bid.bid_total_amount,
                    'location': auction.location,
                    'farmer_name': farmer.name if farmer else 'Unknown',
                    'auction_date': auction.created_at.isoformat(),
                    'completed_date': auction.updated_at.isoformat()
                })
        
        result = {
            'total_won': len(won_auctions),
            'auctions': won_auctions
        }
        
        return jsonify(result), 200
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@bidding_bp.route('/buyer/notifications')
def buyer_notifications():
    """View buyer's notifications"""
    if 'buyer_id_verified' not in session:
        return redirect(url_for('buyer_auth.buyer_login'))
    
    return render_template('buyer_notifications.html')


@bidding_bp.route('/buyer/notifications/api', methods=['GET'])
def get_buyer_notifications():
    """Get buyer's notifications"""
    if 'buyer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    buyer_id = session['buyer_id_verified']
    
    try:
        # Get all notifications for buyer
        notifications = AuctionNotification.query.filter_by(
            user_id=buyer_id,
            user_type='buyer'
        ).order_by(AuctionNotification.created_at.desc()).all()
        
        result = {
            'unread_count': sum(1 for n in notifications if not n.is_read),
            'total_count': len(notifications),
            'notifications': []
        }
        
        for notif in notifications:
            auction = Auction.query.get(notif.auction_id)
            
            result['notifications'].append({
                'notification_id': notif.id,
                'type': notif.notification_type,
                'message': notif.message,
                'auction_id': notif.auction_id,
                'crop_name': auction.crop_name if auction else 'Unknown',
                'is_read': notif.is_read,
                'created_at': notif.created_at.isoformat()
            })
        
        return jsonify(result), 200
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@bidding_bp.route('/buyer/notifications/<notification_id>/read', methods=['POST'])
def mark_notification_read(notification_id):
    """Mark notification as read"""
    if 'buyer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    try:
        notification = AuctionNotification.query.get(notification_id)
        
        if not notification:
            return jsonify({'error': 'Notification not found'}), 404
        
        if notification.user_id != session['buyer_id_verified']:
            return jsonify({'error': 'Unauthorized'}), 403
        
        notification.is_read = True
        db.session.commit()
        
        return jsonify({'success': True}), 200
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@bidding_bp.route('/buyer/dashboard/stats')
def buyer_stats():
    """Get buyer's dashboard statistics"""
    if 'buyer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    buyer_id = session['buyer_id_verified']
    
    try:
        # Count bids
        total_bids = Bid.query.filter_by(buyer_id=buyer_id).count()
        
        # Count active bids (auctions still open)
        active_bids = 0
        for bid in Bid.query.filter_by(buyer_id=buyer_id).all():
            auction = Auction.query.get(bid.auction_id)
            if auction.status == 'active' and datetime.utcnow() < auction.end_time:
                active_bids += 1
        
        # Count winning bids
        winning_bids = 0
        for bid in Bid.query.filter_by(buyer_id=buyer_id).all():
            auction = Auction.query.get(bid.auction_id)
            if bid.bid_price_per_quintal == auction.current_highest_bid and auction.status != 'cancelled':
                winning_bids += 1
        
        # Count won auctions (completed)
        won_auctions = 0
        for bid in Bid.query.filter_by(buyer_id=buyer_id).all():
            auction = Auction.query.get(bid.auction_id)
            if bid.bid_price_per_quintal == auction.current_highest_bid and auction.status == 'completed':
                won_auctions += 1
        
        # Get unread notifications
        unread_notifications = _chat_unread_count('buyer', buyer_id)
        
        return jsonify({
            'total_bids': total_bids,
            'active_bids': active_bids,
            'winning_bids': winning_bids,
            'won_auctions': won_auctions,
            'unread_notifications': unread_notifications
        }), 200
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ==================== AUCTION CHAT SYSTEM ====================

@bidding_bp.route('/buyer/chat/initiate', methods=['POST'])
def initiate_chat():
    """Buyer initiates chat with farmer when winning auction"""
    if 'buyer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    buyer_id = session['buyer_id_verified']
    
    try:
        data = request.get_json()
        auction_id = data.get('auction_id')
        initial_message = data.get('message', '')
        
        if not auction_id:
            return jsonify({'error': 'Auction ID required'}), 400
        
        auction = Auction.query.get(auction_id)
        if not auction:
            return jsonify({'error': 'Auction not found'}), 404
        
        farmer_id = auction.farmer_id
        
        # Check if chat already exists for this buyer-farmer pair on this auction
        from models_marketplace_keep import Chat, ChatMessage
        existing_chat = Chat.query.filter_by(
            buyer_id=buyer_id,
            farmer_id=farmer_id,
            auction_id=auction_id
        ).first()
        
        if existing_chat:
            chat = existing_chat
        else:
            # Create new chat
            chat = Chat(
                buyer_id=buyer_id,
                farmer_id=farmer_id,
                auction_id=auction_id,
                crop_name=auction.crop_name
            )
            db.session.add(chat)
            db.session.flush()
        
        notification_dispatch = None
        # Add initial message if provided
        if initial_message.strip():
            buyer = Buyer.query.get(buyer_id)
            message = ChatMessage(
                chat_id=chat.id,
                sender_type='buyer',
                sender_id=buyer_id,
                sender_name=buyer.buyer_name if buyer else 'Buyer',
                message=initial_message,
                is_read=False
            )
            db.session.add(message)
            chat.last_message_at = datetime.utcnow()
            notification_dispatch = _notify_chat_recipient(
                chat, 'buyer', message.sender_name, initial_message.strip()
            )
        
        db.session.commit()
        _dispatch_chat_notification(notification_dispatch)
        
        return jsonify({
            'success': True,
            'chat_id': chat.id,
            'message': 'Chat initiated successfully'
        }), 201
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@bidding_bp.route('/buyer/chats/list', methods=['GET'])
def get_buyer_chats():
    """Get all chats for buyer"""
    if 'buyer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    buyer_id = session['buyer_id_verified']
    
    try:
        from models_marketplace_keep import Chat
        chats = Chat.query.filter_by(buyer_id=buyer_id, is_active=True).order_by(
            Chat.last_message_at.desc()
        ).all()
        
        chats_data = []
        for chat in chats:
            farmer = Farmer.query.get(chat.farmer_id)
            unread_count = sum(1 for msg in chat.messages if not msg.is_read and msg.sender_type == 'farmer')
            last_message = ChatMessage.query.filter_by(chat_id=chat.id).order_by(
                ChatMessage.created_at.desc(), ChatMessage.id.desc()
            ).first()
            
            chats_data.append({
                'chat_id': chat.id,
                'auction_id': chat.auction_id,
                'farmer_id': chat.farmer_id,
                'farmer_name': farmer.name if farmer else 'Unknown Farmer',
                'crop_name': chat.crop_name,
                'unread_count': unread_count,
                'last_message': last_message.message if last_message else 'No messages yet',
                'last_message_time': last_message.created_at.isoformat() if last_message else None,
                'last_message_sender': last_message.sender_type if last_message else None,
                'updated_at': chat.updated_at.isoformat()
            })
        
        return jsonify({
            'chats': chats_data,
            'total': len(chats_data)
        }), 200
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@bidding_bp.route('/buyer/chat/<chat_id>/messages', methods=['GET'])
def get_chat_messages(chat_id):
    """Get messages in a chat"""
    if 'buyer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    buyer_id = session['buyer_id_verified']
    
    try:
        from models_marketplace_keep import Chat
        chat = Chat.query.get(chat_id)
        
        if not chat:
            return jsonify({'error': 'Chat not found'}), 404
        
        if chat.buyer_id != buyer_id:
            return jsonify({'error': 'Unauthorized'}), 403
        
        messages = ChatMessage.query.filter_by(chat_id=chat_id).order_by(
            ChatMessage.created_at.asc(), ChatMessage.id.asc()
        ).all()
        # Mark farmer messages as read
        for message in messages:
            if message.sender_type == 'farmer' and not message.is_read:
                message.is_read = True
        ChatNotification.query.filter_by(
            chat_id=chat_id,
            recipient_type='buyer',
            recipient_id=buyer_id,
            is_read=False,
        ).update({'is_read': True})
        db.session.commit()
        
        messages_data = [{
            'message_id': msg.id,
            'sender_type': msg.sender_type,
            'sender_name': msg.sender_name,
            'message': msg.message,
            'timestamp': msg.created_at.isoformat(),
            'is_read': msg.is_read
        } for msg in messages]
        
        return jsonify({
            'chat_id': chat_id,
            'messages': messages_data,
            'total': len(messages_data),
            'unread_notification_count': _chat_unread_count('buyer', buyer_id)
        }), 200
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@bidding_bp.route('/buyer/chat/<chat_id>/send', methods=['POST'])
def send_buyer_message(chat_id):
    """Send a message in chat (buyer)"""
    if 'buyer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    buyer_id = session['buyer_id_verified']
    
    try:
        from models_marketplace_keep import Chat, ChatMessage
        chat = Chat.query.get(chat_id)
        
        if not chat:
            return jsonify({'error': 'Chat not found'}), 404
        
        if chat.buyer_id != buyer_id:
            return jsonify({'error': 'Unauthorized'}), 403
        
        data = request.get_json()
        message_text = data.get('message', '').strip()
        
        if not message_text:
            return jsonify({'error': 'Message cannot be empty'}), 400
        
        buyer = Buyer.query.get(buyer_id)
        message = ChatMessage(
            chat_id=chat_id,
            sender_type='buyer',
            sender_id=buyer_id,
            sender_name=buyer.buyer_name if buyer else 'Buyer',
            message=message_text,
            is_read=False
        )
        
        chat.last_message_at = datetime.utcnow()
        db.session.add(message)
        notification_dispatch = _notify_chat_recipient(
            chat, 'buyer', message.sender_name, message_text
        )
        db.session.commit()
        _dispatch_chat_notification(notification_dispatch)
        
        return jsonify({
            'success': True,
            'message_id': message.id,
            'sender_type': message.sender_type,
            'sender_name': message.sender_name,
            'message': message.message,
            'timestamp': message.created_at.isoformat(),
            'is_read': message.is_read
        }), 201
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@bidding_bp.route('/farmer/chats/list', methods=['GET'])
def get_farmer_chats():
    """Get all chats for farmer"""
    if 'farmer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    farmer_id = session['farmer_id_verified']
    
    try:
        from models_marketplace_keep import Chat
        chats = Chat.query.filter_by(farmer_id=farmer_id, is_active=True).order_by(
            Chat.last_message_at.desc()
        ).all()
        
        chats_data = []
        for chat in chats:
            buyer = Buyer.query.get(chat.buyer_id)
            unread_count = sum(1 for msg in chat.messages if not msg.is_read and msg.sender_type == 'buyer')
            last_message = ChatMessage.query.filter_by(chat_id=chat.id).order_by(
                ChatMessage.created_at.desc(), ChatMessage.id.desc()
            ).first()
            
            chats_data.append({
                'chat_id': chat.id,
                'auction_id': chat.auction_id,
                'buyer_id': chat.buyer_id,
                'buyer_name': buyer.buyer_name if buyer else 'Unknown Buyer',
                'buyer_company': buyer.company_name if buyer else 'N/A',
                'crop_name': chat.crop_name,
                'unread_count': unread_count,
                'last_message': last_message.message if last_message else 'No messages yet',
                'last_message_time': last_message.created_at.isoformat() if last_message else None,
                'last_message_sender': last_message.sender_type if last_message else None,
                'updated_at': chat.updated_at.isoformat()
            })
        
        return jsonify({
            'chats': chats_data,
            'total': len(chats_data)
        }), 200
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@bidding_bp.route('/farmer/chat/<chat_id>/messages', methods=['GET'])
def get_farmer_chat_messages(chat_id):
    """Get messages in a chat (farmer view)"""
    if 'farmer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    farmer_id = session['farmer_id_verified']
    
    try:
        from models_marketplace_keep import Chat
        chat = Chat.query.get(chat_id)
        
        if not chat:
            return jsonify({'error': 'Chat not found'}), 404
        
        if chat.farmer_id != farmer_id:
            return jsonify({'error': 'Unauthorized'}), 403
        
        messages = ChatMessage.query.filter_by(chat_id=chat_id).order_by(
            ChatMessage.created_at.asc(), ChatMessage.id.asc()
        ).all()
        # Mark buyer messages as read
        for message in messages:
            if message.sender_type == 'buyer' and not message.is_read:
                message.is_read = True
        Notification.query.filter_by(
            farmer_id=farmer_id,
            notification_type='chat',
            related_type='chat',
            related_id=chat_id,
            is_read=False,
        ).update({'is_read': True})
        db.session.commit()
        
        messages_data = [{
            'message_id': msg.id,
            'sender_type': msg.sender_type,
            'sender_name': msg.sender_name,
            'message': msg.message,
            'timestamp': msg.created_at.isoformat(),
            'is_read': msg.is_read
        } for msg in messages]
        
        return jsonify({
            'chat_id': chat_id,
            'messages': messages_data,
            'total': len(messages_data),
            'unread_notification_count': Notification.query.filter_by(
                farmer_id=farmer_id, is_read=False
            ).count()
        }), 200
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@bidding_bp.route('/farmer/chat/<chat_id>/send', methods=['POST'])
def send_farmer_message(chat_id):
    """Send a message in chat (farmer)"""
    if 'farmer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    farmer_id = session['farmer_id_verified']
    
    try:
        from models_marketplace_keep import Chat, ChatMessage
        chat = Chat.query.get(chat_id)
        
        if not chat:
            return jsonify({'error': 'Chat not found'}), 404
        
        if chat.farmer_id != farmer_id:
            return jsonify({'error': 'Unauthorized'}), 403
        
        data = request.get_json()
        message_text = data.get('message', '').strip()
        
        if not message_text:
            return jsonify({'error': 'Message cannot be empty'}), 400
        
        farmer = Farmer.query.get(farmer_id)
        message = ChatMessage(
            chat_id=chat_id,
            sender_type='farmer',
            sender_id=farmer_id,
            sender_name=farmer.name if farmer else 'Farmer',
            message=message_text,
            is_read=False
        )
        
        chat.last_message_at = datetime.utcnow()
        db.session.add(message)
        notification_dispatch = _notify_chat_recipient(
            chat, 'farmer', message.sender_name, message_text
        )
        db.session.commit()
        _dispatch_chat_notification(notification_dispatch)
        
        return jsonify({
            'success': True,
            'message_id': message.id,
            'sender_type': message.sender_type,
            'sender_name': message.sender_name,
            'message': message.message,
            'timestamp': message.created_at.isoformat(),
            'is_read': message.is_read
        }), 201
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


# ==================== LEADERBOARD ENDPOINTS ====================

@bidding_bp.route('/farmer/leaderboard/activity', methods=['GET'])
def farmer_leaderboard_activity():
    """Get activity-based leaderboard (auctions and revenue)"""
    if 'farmer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    farmer_id = session['farmer_id_verified']
    
    try:
        from sqlalchemy import func
        
        # Get all farmers with their auction stats
        farmers_stats = db.session.query(
            Farmer.id,
            Farmer.name,
            func.count(Auction.id).label('total_auctions'),
            func.sum(Auction.base_price_per_quintal * Auction.quantity_quintals).label('total_revenue')
        ).outerjoin(
            Auction, Farmer.id == Auction.farmer_id
        ).filter(
            Auction.status.in_(['completed', 'active'])
        ).group_by(
            Farmer.id, Farmer.name
        ).order_by(
            func.count(Auction.id).desc(),
            func.sum(Auction.base_price_per_quintal * Auction.quantity_quintals).desc()
        ).all()
        
        # Build leaderboard list
        leaderboard = []
        your_rank = 0
        your_auctions = 0
        your_revenue = 0
        your_data = None
        
        for idx, stat in enumerate(farmers_stats):
            farmer_entry = {
                'farmer_id': stat.id,
                'farmer_name': stat.name,
                'total_auctions': stat.total_auctions or 0,
                'total_revenue': float(stat.total_revenue) if stat.total_revenue else 0,
                'is_you': stat.id == farmer_id
            }
            leaderboard.append(farmer_entry)
            
            if stat.id == farmer_id:
                your_rank = idx + 1
                your_auctions = stat.total_auctions or 0
                your_revenue = float(stat.total_revenue) if stat.total_revenue else 0
                your_data = farmer_entry
        
        # If farmer not in list, add at bottom
        if not your_data:
            your_rank = len(leaderboard) + 1
            your_auctions = 0
            your_revenue = 0
            farmer = Farmer.query.get(farmer_id)
            leaderboard.append({
                'farmer_id': farmer_id,
                'farmer_name': farmer.name if farmer else 'Unknown',
                'total_auctions': 0,
                'total_revenue': 0,
                'is_you': True
            })
        
        # Calculate top 3 farmers
        top_3_auctions = leaderboard[2]['total_auctions'] if len(leaderboard) > 2 else leaderboard[0]['total_auctions']
        top_3_revenue = leaderboard[2]['total_revenue'] if len(leaderboard) > 2 else leaderboard[0]['total_revenue']
        
        auctions_to_top3 = max(0, top_3_auctions - your_auctions)
        revenue_to_top3 = max(0, top_3_revenue - your_revenue)
        
        # Calculate progress percentage (based on distance from top 3)
        if auctions_to_top3 > 0:
            max_gap = leaderboard[0]['total_auctions'] - top_3_auctions if leaderboard else 10
            progress = max(0, min(100, ((auctions_to_top3 - max_gap) / max(max_gap, 1)) * 100)) if max_gap > 0 else 100
        else:
            progress = 100
        
        # Get top crops for the farmer
        top_crops = db.session.query(
            Auction.crop_name,
            func.count(Auction.id).label('count')
        ).filter(
            Auction.farmer_id == farmer_id,
            Auction.status.in_(['completed', 'active'])
        ).group_by(
            Auction.crop_name
        ).order_by(
            func.count(Auction.id).desc()
        ).limit(3).all()
        
        top_crops_data = [
            {'crop_name': crop[0], 'count': crop[1]}
            for crop in top_crops
        ]
        
        # Calculate rank change (simplified - would need historical data for real implementation)
        rank_change = 0  # Default to no change
        
        return jsonify({
            'your_rank': your_rank,
            'total_farmers': len(leaderboard),
            'your_auctions': your_auctions,
            'your_revenue': your_revenue,
            'rank_change': rank_change,
            'auctions_to_top3': auctions_to_top3,
            'revenue_to_top3': revenue_to_top3,
            'progress_to_top3': progress,
            'top_crops': top_crops_data,
            'leaderboard': leaderboard[:50]  # Return top 50
        }), 200
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@bidding_bp.route('/farmer/leaderboard/rewards', methods=['GET'])
def farmer_leaderboard_rewards():
    """Get rewards-based leaderboard (coins)"""
    if 'farmer_id_verified' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    farmer_id = session['farmer_id_verified']
    
    try:
        from sqlalchemy import func
        
        # For now, calculate coins based on completed auctions
        # In future, this will come from a Coins/Rewards table
        farmers_coins = db.session.query(
            Farmer.id,
            Farmer.name,
            func.count(Auction.id).label('completed_auctions'),
            (func.count(Auction.id) * 100).label('total_coins'),  # 100 coins per auction
            (func.count(Auction.id) * 100).label('coins_this_month')  # Simplified
        ).outerjoin(
            Auction, Farmer.id == Auction.farmer_id
        ).filter(
            Auction.status == 'completed'
        ).group_by(
            Farmer.id, Farmer.name
        ).order_by(
            (func.count(Auction.id) * 100).desc()
        ).all()
        
        # Build leaderboard list
        leaderboard = []
        your_rank = 0
        your_coins = 0
        your_coins_month = 0
        your_data = None
        
        for idx, stat in enumerate(farmers_coins):
            farmer_entry = {
                'farmer_id': stat.id,
                'farmer_name': stat.name,
                'total_coins': stat.total_coins or 0,
                'coins_this_month': stat.coins_this_month or 0,
                'is_you': stat.id == farmer_id
            }
            leaderboard.append(farmer_entry)
            
            if stat.id == farmer_id:
                your_rank = idx + 1
                your_coins = stat.total_coins or 0
                your_coins_month = stat.coins_this_month or 0
                your_data = farmer_entry
        
        # If farmer not in list, add at bottom
        if not your_data:
            your_rank = len(leaderboard) + 1
            your_coins = 0
            your_coins_month = 0
            farmer = Farmer.query.get(farmer_id)
            leaderboard.append({
                'farmer_id': farmer_id,
                'farmer_name': farmer.name if farmer else 'Unknown',
                'total_coins': 0,
                'coins_this_month': 0,
                'is_you': True
            })
        
        # Calculate top 1 target
        top_1_coins = leaderboard[0]['total_coins'] if leaderboard else your_coins
        coins_to_top1 = max(0, top_1_coins - your_coins)
        
        # Estimate weeks to top 1 based on current rate
        monthly_rate = max(your_coins_month, 100)  # At least 100 coins per month
        weeks_to_top1 = max(1, round(coins_to_top1 / (monthly_rate / 4)))
        
        # Calculate progress percentage
        if coins_to_top1 > 0:
            max_gap = leaderboard[0]['total_coins'] - (leaderboard[1]['total_coins'] if len(leaderboard) > 1 else 0) if leaderboard else 1000
            progress = max(0, min(100, ((coins_to_top1 - max_gap) / max(max_gap, 1)) * 100)) if max_gap > 0 else 100
        else:
            progress = 100
        
        # Earnings breakdown
        earnings_breakdown = [
            {'source': 'From Auctions', 'coins': max(0, your_coins - 300)},
            {'source': 'Scheme Bonus', 'coins': 150},
            {'source': 'Quality Premium', 'coins': 150}
        ]
        
        # Simplify based on actual coins
        if your_coins < 300:
            earnings_breakdown = [
                {'source': 'From Auctions', 'coins': your_coins},
                {'source': 'Scheme Bonus', 'coins': 0},
                {'source': 'Quality Premium', 'coins': 0}
            ]
        
        rank_change = 0  # Default to no change
        
        return jsonify({
            'your_rank': your_rank,
            'total_farmers': len(leaderboard),
            'your_coins': your_coins,
            'your_coins_this_month': your_coins_month,
            'rank_change': rank_change,
            'coins_to_top1': coins_to_top1,
            'weeks_to_top1': weeks_to_top1,
            'progress_to_top1': progress,
            'earnings_breakdown': earnings_breakdown,
            'leaderboard': leaderboard[:50]  # Return top 50
        }), 200
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ==================== LEADERBOARD PAGE ROUTE ====================

@bidding_bp.route('/farmer/leaderboard')
def farmer_leaderboard_page():
    """View farmer leaderboard with activity and rewards tabs"""
    if 'farmer_id_verified' not in session:
        return redirect(url_for('auth.login'))
    
    farmer_id = session['farmer_id_verified']
    farmer = Farmer.query.get(farmer_id)
    
    if not farmer:
        return redirect(url_for('auth.login'))
    
    return render_template('farmer_leaderboard.html', farmer=farmer)

