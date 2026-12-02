"""
Crop Economics & Cultivation Financial Analytics Routes
Provides detailed cost of cultivation, input breakdowns, yield benchmarks,
MSP vs market price realization, and profit-per-acre analysis for oilseeds.
"""

from flask import Blueprint, render_template, jsonify, session, request, redirect, url_for
from functools import wraps
from copy import deepcopy

crop_economics_bp = Blueprint('crop_economics', __name__, url_prefix='/crop-economics')


def economics_with_field_diagnosis():
    """Overlay the latest diagnosis on a response copy; baseline constants stay immutable."""
    crops = deepcopy(CULTIVATION_ECONOMICS)
    diagnosis = session.get('latest_field_diagnosis') or {}
    crop_id = str(diagnosis.get('crop_name', '')).lower()
    if crop_id not in crops:
        return crops
    crop = crops[crop_id]
    baseline = max(float(diagnosis.get('baseline_yield_qtl') or 1), 1)
    loss_ratio = max(0.0, min(0.9, 1 - float(diagnosis.get('adjusted_yield_qtl') or baseline) / baseline))
    crop['healthy_benchmark_yield_qtl'] = crop['benchmark_yield_qtl']
    crop['benchmark_yield_qtl'] = round(crop['benchmark_yield_qtl'] * (1 - loss_ratio), 2)
    crop['field_diagnosis'] = diagnosis
    crop['gross_revenue'] = round(crop['benchmark_yield_qtl'] * crop['market_price_per_qtl'])
    crop['net_profit'] = round(crop['gross_revenue'] - crop['total_cost'] - float(diagnosis.get('treatment_cost') or 0))
    crop['recommendations'].insert(0, diagnosis.get('treatment_summary', 'Review the latest field inspection.'))
    return crops


def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'farmer_id_verified' not in session:
            if not request.path.startswith('/crop-economics/api'):
                return redirect(url_for('auth.login'))
            return jsonify({'error': 'Unauthorized'}), 401
        return f(*args, **kwargs)
    return decorated_function


# Comprehensive Agronomic Cultivation Cost Data for Indian Oilseeds (per Acre)
CULTIVATION_ECONOMICS = {
    'mustard': {
        'id': 'mustard',
        'name': 'Mustard',
        'name_hi': 'सरसों',
        'name_gu': 'રાઈ / સરસવ',
        'botanical': 'Brassica juncea',
        'icon': '🌾',
        'duration_days': '105-120 days',
        'season': 'Rabi (Oct - March)',
        'benchmark_yield_qtl': 11.5,
        'msp_per_qtl': 5650,
        'market_price_per_qtl': 6150,
        'inputs': {
            'land_prep': {'label': 'Land Preparation & Tillage', 'cost': 2000, 'share': 10.8},
            'seeds': {'label': 'Quality Certified Seeds', 'cost': 950, 'share': 5.1},
            'fertilizers': {'label': 'Fertilizers & FYM / Bio-fertilizers', 'cost': 3200, 'share': 17.3},
            'irrigation': {'label': 'Irrigation & Water Management', 'cost': 1800, 'share': 9.7},
            'plant_protection': {'label': 'Plant Protection & Pest Control', 'cost': 1650, 'share': 8.9},
            'labor_sowing': {'label': 'Sowing & Intercultural Labor', 'cost': 4500, 'share': 24.3},
            'harvesting': {'label': 'Harvesting, Threshing & Bagging', 'cost': 4400, 'share': 23.8},
        },
        'total_cost': 18500,
        'gross_revenue': 70725,
        'net_profit': 52225,
        'profit_at_msp': 46475,
        'bc_ratio': 3.82,
        'breakeven_yield_qtl': 3.01,
        'breakeven_price_per_qtl': 1608,
        'recommendations': [
            'Adopt line sowing with 45cm x 15cm spacing to maximize branching and yield.',
            'Apply sulfur @ 40 kg/ha to significantly boost oil content by 2-3%.',
            'Pre-sowing irrigation ensures uniform germination in dry loam soils.'
        ]
    },
    'soybean': {
        'id': 'soybean',
        'name': 'Soybean',
        'name_hi': 'सोयाबीन',
        'name_gu': 'સોયાબીન',
        'botanical': 'Glycine max',
        'icon': '🫘',
        'duration_days': '95-105 days',
        'season': 'Kharif (June - Oct)',
        'benchmark_yield_qtl': 9.8,
        'msp_per_qtl': 4892,
        'market_price_per_qtl': 5450,
        'inputs': {
            'land_prep': {'label': 'Deep Summer Ploughing & Tillage', 'cost': 1800, 'share': 9.2},
            'seeds': {'label': 'Certified Seed & Rhizobium Treatment', 'cost': 2400, 'share': 12.2},
            'fertilizers': {'label': 'NPK, Micronutrients & Phosphorus', 'cost': 3100, 'share': 15.8},
            'irrigation': {'label': 'Protective Irrigation / Drainage', 'cost': 1850, 'share': 9.4},
            'plant_protection': {'label': 'Weedicide & Girdle Beetle Control', 'cost': 1750, 'share': 8.9},
            'labor_sowing': {'label': 'Broadbed Furrow Sowing & Labor', 'cost': 4800, 'share': 24.5},
            'harvesting': {'label': 'Combine / Manual Harvesting & Threshing', 'cost': 3900, 'share': 19.9},
        },
        'total_cost': 19600,
        'gross_revenue': 53410,
        'net_profit': 33810,
        'profit_at_msp': 28341,
        'bc_ratio': 2.72,
        'breakeven_yield_qtl': 3.60,
        'breakeven_price_per_qtl': 2000,
        'recommendations': [
            'Inoculate seeds with Rhizobium culture and PSB to enhance nitrogen fixation.',
            'Maintain BBF (Broad Bed Furrow) layout to protect against waterlogging during heavy monsoons.',
            'Harvest at 14-16% pod moisture to prevent pod shattering and seed breakage.'
        ]
    },
    'groundnut': {
        'id': 'groundnut',
        'name': 'Groundnut',
        'name_hi': 'मूंगफली',
        'name_gu': 'મગફળી',
        'botanical': 'Arachis hypogaea',
        'icon': '🥜',
        'duration_days': '115-125 days',
        'season': 'Kharif / Summer',
        'benchmark_yield_qtl': 13.2,
        'msp_per_qtl': 6783,
        'market_price_per_qtl': 7300,
        'inputs': {
            'land_prep': {'label': 'Deep Tillage & Bed Formation', 'cost': 2200, 'share': 8.1},
            'seeds': {'label': 'Kernels & Trichoderma Treatment', 'cost': 5500, 'share': 20.2},
            'fertilizers': {'label': 'Gypsum Application & FYM / DAP', 'cost': 3800, 'share': 14.0},
            'irrigation': {'label': 'Sprinkler / Furrow Irrigation', 'cost': 3200, 'share': 11.8},
            'plant_protection': {'label': 'Tikka Disease & White Grub Management', 'cost': 2200, 'share': 8.1},
            'labor_sowing': {'label': 'Sowing, Weeding & Earthing-up', 'cost': 6500, 'share': 23.9},
            'harvesting': {'label': 'Digging, Pod Stripping & Drying', 'cost': 3800, 'share': 14.0},
        },
        'total_cost': 27200,
        'gross_revenue': 96360,
        'net_profit': 69160,
        'profit_at_msp': 62335,
        'bc_ratio': 3.54,
        'breakeven_yield_qtl': 3.73,
        'breakeven_price_per_qtl': 2060,
        'recommendations': [
            'Apply Gypsum @ 200 kg/acre at 40-45 DAS (flowering stage) to ensure full pod development.',
            'Avoid disturbing soil during peg penetration stage to prevent peg damage.',
            'Dry pods to 8% moisture before storing to avoid aflatoxin contamination.'
        ]
    },
    'sesame': {
        'id': 'sesame',
        'name': 'Sesame',
        'name_hi': 'तिल',
        'name_gu': 'તલ',
        'botanical': 'Sesamum indicum',
        'icon': '🌱',
        'duration_days': '85-95 days',
        'season': 'Kharif / Semi-rabi',
        'benchmark_yield_qtl': 4.2,
        'msp_per_qtl': 9267,
        'market_price_per_qtl': 8400,
        'inputs': {
            'land_prep': {'label': 'Fine Tilth Seedbed Preparation', 'cost': 1600, 'share': 10.8},
            'seeds': {'label': 'Certified Seed & Fungicide Treatment', 'cost': 800, 'share': 5.4},
            'fertilizers': {'label': 'Balanced NPK & Micronutrients', 'cost': 2100, 'share': 14.2},
            'irrigation': {'label': 'Critical Stage Irrigation (Flowering)', 'cost': 1400, 'share': 9.5},
            'plant_protection': {'label': 'Phyllody & Leaf Roller Control', 'cost': 1500, 'share': 10.1},
            'labor_sowing': {'label': 'Line Sowing, Thinning & Weeding', 'cost': 3800, 'share': 25.7},
            'harvesting': {'label': 'Manual Cutting, Stacking & Threshing', 'cost': 3600, 'share': 24.3},
        },
        'total_cost': 14800,
        'gross_revenue': 35280,
        'net_profit': 20480,
        'profit_at_msp': 24121,
        'bc_ratio': 2.38,
        'breakeven_yield_qtl': 1.76,
        'breakeven_price_per_qtl': 3523,
        'recommendations': [
            'Perform thinning at 15-20 DAS to maintain optimal plant population without overcrowding.',
            'Rotate crops with legumes to suppress sesame root rot and wilt pathogens.',
            'Harvest when lower leaves turn yellow and bottom capsules start opening.'
        ]
    },
    'sunflower': {
        'id': 'sunflower',
        'name': 'Sunflower',
        'name_hi': 'सूरजमुखी',
        'name_gu': 'સૂર્યમુખી',
        'botanical': 'Helianthus annuus',
        'icon': '🌻',
        'duration_days': '90-100 days',
        'season': 'Zaid / Spring / Kharif',
        'benchmark_yield_qtl': 8.5,
        'msp_per_qtl': 7280,
        'market_price_per_qtl': 6750,
        'inputs': {
            'land_prep': {'label': 'Land Preparation & Ridges', 'cost': 1800, 'share': 9.6},
            'seeds': {'label': 'High Yielding Hybrid Seed', 'cost': 2100, 'share': 11.2},
            'fertilizers': {'label': 'NPK & Boron Application', 'cost': 3400, 'share': 18.1},
            'irrigation': {'label': 'Irrigation at Bud & Flowering', 'cost': 2200, 'share': 11.7},
            'plant_protection': {'label': 'Head Borer & Alternaria Blight', 'cost': 1600, 'share': 8.5},
            'labor_sowing': {'label': 'Sowing, Hand Pollination & Labor', 'cost': 4100, 'share': 21.8},
            'harvesting': {'label': 'Head Threshing & Sun Drying', 'cost': 3600, 'share': 19.1},
        },
        'total_cost': 18800,
        'gross_revenue': 57375,
        'net_profit': 38575,
        'profit_at_msp': 43080,
        'bc_ratio': 3.05,
        'breakeven_yield_qtl': 2.78,
        'breakeven_price_per_qtl': 2211,
        'recommendations': [
            'Spray Borax @ 2g/litre at ray floret stage to ensure maximum seed filling.',
            'Maintain honeybee colonies in field for natural cross-pollination.',
            'Harvest when back side of head turns golden lemon-yellow.'
        ]
    },
    'linseed': {
        'id': 'linseed',
        'name': 'Linseed (Flaxseed)',
        'name_hi': 'अलसी',
        'name_gu': 'અળસી',
        'botanical': 'Linum usitatissimum',
        'icon': '🌾',
        'duration_days': '115-125 days',
        'season': 'Rabi (Oct - March)',
        'benchmark_yield_qtl': 6.5,
        'msp_per_qtl': 5600,
        'market_price_per_qtl': 5850,
        'inputs': {
            'land_prep': {'label': 'Ploughing & Harrowing', 'cost': 1500, 'share': 11.3},
            'seeds': {'label': 'Treated High-Yield Seed', 'cost': 1100, 'share': 8.3},
            'fertilizers': {'label': 'Basal Fertilizers (N:P:K)', 'cost': 2300, 'share': 17.3},
            'irrigation': {'label': 'Light Irrigations (2 turns)', 'cost': 1200, 'share': 9.0},
            'plant_protection': {'label': 'Rust & Powdery Mildew Spray', 'cost': 1200, 'share': 9.0},
            'labor_sowing': {'label': 'Sowing & Hand Weeding', 'cost': 3200, 'share': 24.1},
            'harvesting': {'label': 'Harvesting & Machine Threshing', 'cost': 2800, 'share': 21.1},
        },
        'total_cost': 13300,
        'gross_revenue': 38025,
        'net_profit': 24725,
        'profit_at_msp': 23100,
        'bc_ratio': 2.86,
        'breakeven_yield_qtl': 2.27,
        'breakeven_price_per_qtl': 2046,
        'recommendations': [
            'Linseed is an excellent low-water rabi crop for rice-fallow systems.',
            'Sow by October end to escape powdery mildew attack during peak flowering.',
            'Store seeds at < 9% moisture to maintain omega-3 fatty acid concentration.'
        ]
    }
}


@crop_economics_bp.route('/', methods=['GET'])
@crop_economics_bp.route('', methods=['GET'])
@crop_economics_bp.route('/dashboard', methods=['GET'])
@login_required
def dashboard():
    """Serve dedicated Crop Economics & Cultivation Analytics Dashboard"""
    return render_template('crop_economics.html', crops=economics_with_field_diagnosis())


@crop_economics_bp.route('/api/cultivation-data', methods=['GET'])
@login_required
def get_cultivation_data():
    """Get full agronomic cost structure and returns for all oilseed crops"""
    crop_filter = request.args.get('crop', None)
    if crop_filter and crop_filter.lower() in CULTIVATION_ECONOMICS:
        return jsonify(economics_with_field_diagnosis()[crop_filter.lower()])
    return jsonify(economics_with_field_diagnosis())


# ---------------- Backward Compatibility Fallbacks ----------------
# In case any client components still invoke the old endpoints:
from routes.market_prices import (
    get_markets as mp_get_markets,
    get_prices as mp_get_prices,
    get_price_history as mp_get_price_history,
    get_comparison as mp_get_comparison,
    get_top_crops as mp_get_top_crops,
    get_market_details as mp_get_market_details
)

@crop_economics_bp.route('/api/markets', methods=['GET'])
@login_required
def get_markets():
    return mp_get_markets()

@crop_economics_bp.route('/api/prices', methods=['GET'])
@login_required
def get_prices():
    return mp_get_prices()

@crop_economics_bp.route('/api/price-history/<crop>', methods=['GET'])
@login_required
def get_price_history(crop):
    return mp_get_price_history(crop)

@crop_economics_bp.route('/api/comparison', methods=['GET'])
@login_required
def get_comparison():
    return mp_get_comparison()

@crop_economics_bp.route('/api/top-crops', methods=['GET'])
@login_required
def get_top_crops():
    return mp_get_top_crops()

@crop_economics_bp.route('/api/market-details/<crop>', methods=['GET'])
@login_required
def get_market_details(crop):
    return mp_get_market_details(crop)
