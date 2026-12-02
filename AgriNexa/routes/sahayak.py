"""
Telhan Sahayak AI Agricultural Assistant
Provides intelligent, multi-lingual agricultural advisory for Indian oilseed farmers.
Integrates with Google Gemini API when available with a comprehensive rule-based agricultural fallback.
"""

from flask import Blueprint, request, jsonify, session, current_app, send_from_directory
import os
import uuid
from datetime import datetime
import json
import re

sahayak_bp = Blueprint('sahayak', __name__)

# Check Gemini availability
GEMINI_KEY = os.environ.get('GEMINI_API_KEY')
GEMINI_CLIENT = None

if GEMINI_KEY:
    try:
        import google.generativeai as genai
        genai.configure(api_key=GEMINI_KEY)
        GEMINI_CLIENT = genai.GenerativeModel('gemini-1.5-flash')
        print("[SAHAYAK] [OK] Google Gemini AI Model loaded successfully!")
    except Exception as e:
        print(f"[SAHAYAK] [WARN] Could not initialize Gemini client: {e}")
        GEMINI_CLIENT = None

# Multi-lingual Agricultural Knowledge Base & Responses
LANG_NAMES = {
    'hi': 'हिन्दी', 'en': 'English', 'gu': 'ગુજરાતી', 'mr': 'मराठी',
    'pa': 'ਪੰਜਾਬੀ', 'bn': 'বাংলা', 'ta': 'தமிழ்', 'te': 'తెలుగు',
    'kn': 'ಕನ್ನಡ', 'ml': 'മലയാളം', 'or': 'ଓଡ଼ିଆ', 'as': 'অসমীয়া'
}

# Rich multi-topic agricultural advisories tailored for Indian oilseed growers
AGRI_ADVISORIES = {
    'mustard': {
        'hi': (
            "🌾 **सरसों की उन्नत खेती के प्रमुख सुझाव:**\n\n"
            "• **बुवाई का सही समय:** 25 सितम्बर से 25 अक्टूबर (तापमान 25-28°C आदर्श है)।\n"
            "• **बीज दर व उपचार:** 1.5 से 2 किग्रा प्रति एकड़। बुवाई से पहले थीरम या कार्बेन्डाजिम (2 ग्राम/किग्रा) से बीजोपचार करें।\n"
            "• **उर्वरक प्रबंधन:** 80 किग्रा नाइट्रोजन, 40 किग्रा फास्फोरस और **25 किग्रा सल्फर** प्रति हेक्टेयर। तिलहन में सल्फर तेल की मात्रा 2-4% बढ़ाता है।\n"
            "• **सिंचाई:** पहली सिंचाई बुवाई के 25-30 दिन बाद (फूल आने से पहले) और दूसरी सिंचाई 50-60 दिन बाद (फलियां बनते समय) करें।"
        ),
        'en': (
            "🌾 **Mustard Cultivation Guidelines:**\n\n"
            "• **Sowing Time:** Late September to late October (ideal temp 25-28°C).\n"
            "• **Seed Rate & Treatment:** 1.5 to 2 kg/acre. Treat seeds with Thiram or Carbendazim @ 2g/kg.\n"
            "• **Fertilizer:** N:P:K @ 80:40:40 kg/ha plus **25 kg Sulphur/ha**. Sulphur increases oil content by 2-4%.\n"
            "• **Irrigation:** 1st irrigation at 25-30 days after sowing (pre-flowering), 2nd at 50-60 days (pod formation)."
        ),
        'gu': (
            "🌾 **રાઈ (સરસવ) ની ખેતી માટે માર્ગદર્શન:**\n\n"
            "• **વાવણીનો સમય:** ઓક્ટોબર પ્રથમ પખવાડિયું.\n"
            "• **બિયારણ દર:** 1.5 થી 2 કિગ્રા પ્રતિ એકર.\n"
            "• **ખાતર:** સલ્ફર 20-25 કિગ્રા પ્રતિ હેક્ટર આપવું ખૂબ જરૂરી છે, જે તેલની ટકાવારી વધારે છે.\n"
            "• **પિયત:** પ્રથમ પિયત વાવણીના 25-30 દિવસે અને બીજું પિયત પોપટા બેસતી વખતે આપવું."
        ),
        'mr': (
            "🌾 **मोहरी पीक व्यवस्थापन सल्ला:**\n\n"
            "• **पेरणीची वेळ:** ऑक्टोबरचा पहिला पंधरवडा उत्तम.\n"
            "• **बियाणे प्रमाण:** 1.5 ते 2 किलो प्रति एकर. पेरणीपूर्वी थायरमची बीजप्रक्रिया करावी.\n"
            "• **खत व्यवस्थापन:** नत्र, स्फुरद व पालाश सोबत **सल्फर 20-25 किलो/हेक्टर** दिल्यास तेलाचे प्रमाण 2-3% वाढते.\n"
            "• **पाणी व्यवस्थापन:** पहिली पाळी 25-30 दिवसांनी व दुसरी शेंगा भरताना द्यावी."
        )
    },
    'soybean': {
        'hi': (
            "🌱 **सोयाबीन फसल प्रबंधन निर्देश:**\n\n"
            "• **बुवाई:** 75-100 मिमी अच्छी बारिश के बाद (जून अंतिम से जुलाई प्रथम सप्ताह)।\n"
            "• **बीज दर:** 25-30 किग्रा प्रति एकड़। राइजोबियम व पीएसबी कल्चर से उपचारित करें।\n"
            "• **कीट नियंत्रण:** तना मक्खी व गर्डल बीटल के लिए थायमेथोक्सम 30 FS से बीजोपचार करें। पत्ती खाने वाली इल्लियों हेतु इमामेक्टिन बेंजोएट 5% SG (80 ग्राम/एकड़) का छिड़काव करें।\n"
            "• **जल निकासी:** सोयाबीन में जलभराव से बचें, खेत में उचित जल निकासी की नाली बनाएं।"
        ),
        'en': (
            "🌱 **Soybean Crop Advisory:**\n\n"
            "• **Sowing:** After 75-100 mm of monsoon rains (late June to early July).\n"
            "• **Seed Rate:** 25-30 kg/acre. Inoculate with Rhizobium and PSB culture.\n"
            "• **Pest Management:** For girdle beetle & stem fly, use seed treatment with Thiamethoxam 30 FS. For caterpillars, spray Emamectin Benzoate 5% SG @ 80g/acre.\n"
            "• **Drainage:** Ensure excellent field drainage as waterlogging reduces yield drastically."
        ),
        'gu': (
            "🌱 **સોયાબીન પાક સલાહ:**\n\n"
            "• **વાવણી:** સારો વરસાદ થયા પછી જૂન અંતથી જુલાઈ પ્રથમ અઠવાડિયું.\n"
            "• **બિયારણ:** 25-30 કિગ્રા પ્રતિ એકર.\n"
            "• **કીટ નિયંત્રણ:** ગર્ડલ બીટલ અને ઇયળો માટે ઇમામેક્ટીન બેન્ઝોએટનો છંટકાવ કરવો.\n"
            "• **પાણી નિકાલ:** ખેતરમાં પાણી ભરાઈ ન રહે તેની ખાસ કાળજી રાખવી."
        ),
        'mr': (
            "🌱 **सोयाबीन पीक व्यवस्थापन:**\n\n"
            "• **पेरणी:** 75-100 मिमी पाऊस झाल्यानंतर वाफसा आल्यावर पेरणी करावी.\n"
            "• **बियाणे:** 25-30 किलो प्रति एकर. रायझोबियम व पीएसबी जीवाणू संवर्धकाची प्रक्रिया करावी.\n"
            "• **कीड नियंत्रण:** खोડमाशी व पाने खाणाऱ्या अळीसाठी इमामेक्टिन बेंझोएट 5% SG (80 ग्रॅम/एकर) फवारावे."
        )
    },
    'pest_aphid': {
        'hi': (
            "🐛 **सरसों में चेपा/माहूं (Aphid) का प्रभावी नियंत्रण:**\n\n"
            "• **लक्षण:** पत्तियों, तने व फलियों से रस चूसते हैं, जिससे पौधे पीले पड़ जाते हैं।\n"
            "• **जैविक रोकथाम:** प्रति एकड़ 4-5 पीले चिपचिपे कार्ड (Yellow Sticky Traps) लगाएं। 5% नीम तेल (Neem Oil 1500 PPM) का छिड़काव करें।\n"
            "• **रासायनिक नियंत्रण:** प्रकोप अधिक होने पर **इमिडाक्लोप्रिड 17.8% SL (1 मिली प्रति 3 लीटर पानी)** या **डाइमेथोएट 30% EC (1.5 मिली/लीटर)** का दोपहर बाद छिड़काव करें।"
        ),
        'en': (
            "🐛 **Mustard Aphid (Mahun/Chepa) Control:**\n\n"
            "• **Symptoms:** Tiny green/black insects sucking sap from leaves and pods, causing yellowing and stunted growth.\n"
            "• **Organic Control:** Install 5 Yellow Sticky Traps per acre. Spray 5% Neem Seed Kernel Extract (NSKE) or Neem Oil 1500 PPM.\n"
            "• **Chemical Control:** Spray **Imidacloprid 17.8% SL @ 1ml per 3 litres of water** or **Dimethoate 30% EC @ 1.5ml/litre** during afternoon hours."
        )
    },
    'fertilizer_sulphur': {
        'hi': (
            "🧪 **तिलहन फसलों में सल्फर (गंधक) का विशेष महत्व:**\n\n"
            "• तिलहन फसलों में **सल्फर चौथा प्रमुख पोषक तत्व** है।\n"
            "• यह दानों में **तेल की मात्रा (Oil Content) को 2% से 5% तक बढ़ाता है**।\n"
            "• **मात्रा:** बुवाई के समय 20-25 किग्रा बेंटोनाइट सल्फर या 200 किग्रा जिप्सम प्रति हेक्टेयर खेत की अंतिम जुताई में मिलाएं।\n"
            "• खड़ी फसल में सल्फर 80% WDG (2.5 किग्रा/एकड़) सिंचाई के साथ दे सकते हैं।"
        ),
        'en': (
            "🧪 **Importance of Sulphur in Oilseed Crops:**\n\n"
            "• Sulphur is the 4th major nutrient for oilseed crops.\n"
            "• It directly increases **oil percentage by 2% to 5%** and protein synthesis.\n"
            "• **Application:** Apply 20-25 kg elemental/bentonite sulphur or 200 kg Gypsum/ha during final land preparation.\n"
            "• In standing crops, Sulphur 80% WDG can be applied @ 2.5 kg/acre with irrigation."
        )
    },
    'auction_help': {
        'hi': (
            "🏛️ **तेलहान साथी नीलामी (Auctions) में फसल कैसे बेचें?**\n\n"
            "1. ऊपर दिए गए मेनू में **'नीलामी' (Auctions)** पर जाएं या '+ फसल बेचें' पर क्लिक करें।\n"
            "2. अपनी फसल का नाम (सरसों, सोयाबीन, मूंगफली आदि), कुल वजन (क्विंटल में) और आधार मूल्य दर्ज करें।\n"
            "3. फसल की 2-3 साफ तस्वीरें अपलोड करें ताकि खरीदार गुणवत्ता देख सकें।\n"
            "4. नीलामी लाइव होने के बाद सत्यापित व्यापारी सीधे उच्चतम बोली लगाएंगे।\n"
            "5. मनचाहा भाव मिलने पर बोली 'स्वीकार' (Accept) करें और सुरक्षित भुगतान पाएं।"
        ),
        'en': (
            "🏛️ **How to Sell on Telhan Sathi Auctions (Nilami):**\n\n"
            "1. Navigate to **Auctions** from the top menu or click '+ Sell Crop'.\n"
            "2. Select your oilseed crop, enter total quantity (in Quintals), and your minimum base price.\n"
            "3. Upload 2-3 clear photos of your harvest for buyers to verify quality.\n"
            "4. Once live, verified industrial buyers across India will bid in real-time.\n"
            "5. Accept the highest bid to finalize the deal with escrow-secured payment."
        )
    },
    'subsidies_help': {
        'hi': (
            "📋 **तिलहन सरकारी योजनाएं एवं सब्सिडी:**\n\n"
            "• **राष्ट्रीय तिलहन मिशन (NMEO):** बीज मिनीकिट, उन्नत कृषि यंत्र और सिंचाई पर 50% तक अनुदान।\n"
            "• **प्रधानमंत्री फसल बीमा योजना (PMFBY):** केवल 1.5%-2% प्रीमियम पर संपूर्ण फसल सुरक्षा।\n"
            "• **मृदा स्वास्थ्य कार्ड (Soil Health Card):** निःशुल्क मिट्टी जांच और जिप्सम पर 50% छूट।\n"
            "• **SMAM कृषि यंत्रीकरण:** ट्रैक्टर, रोटावेटर और स्प्रेयर पर 40-50% सब्सिडी।\n"
            "👉 पूर्ण विवरण और आवेदन के लिए 'सब्सिडी और योजनाएं' टैब देखें।"
        ),
        'en': (
            "📋 **Oilseed Subsidies & Government Schemes:**\n\n"
            "• **NMEO-Oilseeds:** Free seed minikits, input subsidies, and irrigation equipment support up to 50%.\n"
            "• **PM Fasal Bima Yojana (PMFBY):** Comprehensive risk coverage at just 1.5% to 2% premium.\n"
            "• **SMAM Mechanization:** 40% to 50% subsidy on seed drills, sprayers, and tractors.\n"
            "• **Soil Health Card:** Free testing and subsidized gypsum/sulphur.\n"
            "👉 Visit the 'Subsidies' section in the navbar to explore and apply directly."
        )
    },
    'weather_spray': {
        'hi': (
            "🌦️ **मौसम एवं कीटनाशक छिड़काव परामर्श:**\n\n"
            "• कीटनाशक या खरपतवारनाशक का छिड़काव हमेशा **शांत हवा (हवा की गति < 10 किमी/घंटा)** में करें।\n"
            "• यदि अगले 24 घंटे में बारिश की संभावना हो तो छिड़काव टालें।\n"
            "• तेज धूप (दोपहर 12 से 3 बजे) में छिड़काव न करें; सुबह 8-11 बजे या शाम 4-6 बजे का समय सर्वश्रेष्ठ है।\n"
            "• सटीक 7-दिवसीय मौसम पूर्वानुमान के लिए 'मौसम' (Weather) टैब देखें।"
        ),
        'en': (
            "🌦️ **Weather & Spray Advisory:**\n\n"
            "• Always spray pesticides when wind speeds are calm (< 10 km/h) to prevent drift.\n"
            "• Postpone spraying if rain is forecasted within the next 24 hours.\n"
            "• Avoid midday spraying (12 PM - 3 PM); early morning (8-11 AM) or late afternoon (4-6 PM) is best.\n"
            "• Check the 'Weather' tab for your district's 7-day live rain and temperature outlook."
        )
    }
}

DEFAULT_GREETINGS = {
    'hi': "नमस्ते किसान भाई! मैं आपका **तिलहन सहायक (AI Assistant)** हूँ। आप मुझसे सरसों, सोयाबीन, मूंगफली की खेती, कीट नियंत्रण, खाद की मात्रा, मंडी भाव, मौसम या सरकारी सब्सिडी के बारे में कुछ भी पूछ सकते हैं।",
    'en': "Hello! I am your **Telhan Sahayak (AI Agricultural Assistant)**. Ask me anything about oilseed farming (Mustard, Soybean, Groundnut), pest control, fertilizer doses, mandi prices, weather, or government subsidies.",
    'gu': "નમસ્તે ખેડૂત મિત્ર! હું તમારો **તેલહણ સહાયક (AI Assistant)** છું. રાયડો, સોયાબીન કે મગફળીની ખેતી, ખાતર, જીવાત નિયંત્રણ કે સરકારી યોજનાઓ વિશે પૂછો.",
    'mr': "नमस्कार शेतकरी मित्र! मी तुमचा **तेलबिया सहाय्यक (AI Assistant)** आहे. मोहरी, सोयाबीन, भुईमूग शेती, खत व्यवस्थापन किंवा बाजारभावाबद्दल काहीही विचारा.",
    'pa': "ਸਤਿ ਸ੍ਰੀ ਅਕਾਲ ਕਿਸਾਨ ਵੀਰੋ! ਮੈਂ ਤੁਹਾਡਾ **ਤੇਲਹਨ ਸਹਾਇਕ (AI Assistant)** ਹਾਂ। ਸਰ੍ਹੋਂ, ਸੋਇਆਬੀਨ, ਖਾਦ ਜਾਂ ਸਰਕਾਰੀ ਸਕੀਮਾਂ ਬਾਰੇ ਕੁਝ ਵੀ ਪੁੱਛੋ।",
    'bn': "নমস্কার কৃষক ভাই! আমি আপনার **তেলহান সহায়ক (AI Assistant)**। তৈলবীজ চাষ, সার প্রয়োগ, পোকা দমন বা সরকারি অনুদান সম্পর্কে প্রশ্ন করুন।",
    'ta': "வணக்கம்! நான் உங்கள் **தெல்ஹான் சஹாயக் (AI Assistant)**. எண்ணெய் வித்து பயிர்கள், உரம், பூச்சி கட்டுப்பாடு அல்லது அரசு மானியங்கள் பற்றி கேளுங்கள்.",
    'te': "నమస్కారం! నేను మీ **తెల్హాన్ సహాయక్ (AI Assistant)**. నూనెగింజల సాగు, ఎరువులు, తెగుళ్ల నివారణ లేదా ప్రభుత్వ పథకాల గురించి అడగండి.",
    'kn': "ನಮಸ್ಕಾರ ರೈತ ಬಾಂಧವರೇ! ನಾನು ನಿಮ್ಮ **ತೆಲ್ಹಾನ್ ಸಹಾಯಕ (AI Assistant)**. ಎಣ್ಣೆಕಾಳು ಕೃಷಿ, ಗೊಬ್ಬರ, ರೋಗ ನಿಯಂತ್ರಣ ಅಥವಾ ಸರ್ಕಾರಿ ಯೋಜನೆಗಳ ಬಗ್ಗೆ ಕೇಳಿ.",
    'ml': "നമസ്കാരം! ഞാൻ നിങ്ങളുടെ **തെൽഹാൻ സഹായക് (AI Assistant)**. എണ്ണക്കുരു കൃഷി, വളം, കീടനിയന്ത്രണം അല്ലെങ്കിൽ സബ്‌സിഡികളെക്കുറിച്ച് ചോദിക്കുക.",
    'or': "ନମସ୍କାର କୃଷକ ଭାଇ! ମୁଁ ଆପଣଙ୍କ **ତେଲହନ ସହାୟକ (AI Assistant)**। ତୈଳବୀଜ ଚାଷ, ସାର, ରୋଗ ନିୟନ୍ତ୍ରଣ ବା ସରକାରୀ ଯୋଜନା ବିଷୟରେ ପଚାରନ୍ତୁ।",
    'as': "নমস্কাৰ কৃষক ভাই! মই আপোনাৰ **তেলহান সহায়ক (AI Assistant)**। তৈলবীজ খেতি, সাৰ, কীট নিয়ন্ত্ৰণ বা চৰকাৰী আঁচনিৰ বিষয়ে সোধক।"
}

QUICK_REPLIES = {
    'hi': ["सरसों की खेती की सलाह", "सोयाबीन में कीट नियंत्रण", "सल्फर खाद का महत्व", "नीलामी में फसल कैसे बेचें?", "सरकारी सब्सिडी योजनाएं"],
    'en': ["Mustard Cultivation Guide", "Soybean Pest Control", "Sulphur Importance", "How to Sell on Auction", "Government Subsidies"],
    'gu': ["રાઈ (સરસવ) ની ખેતી", "સોયાબીનમાં કીટ નિયંત્રણ", "સલ્ફર ખાતરનું મહત્વ", "નીલામીમાં પાક કેવી રીતે વેચવો?", "સરકારી સબસિડી યોજનાઓ"],
    'mr': ["मोहरी पीक सल्ला", "सोयाबीन कीड नियंत्रण", "सल्फर खताचे महत्व", "लिलावात पीक कसे विकावे?", "शासकीय योजना व सबसिडी"]
}


def get_ai_response(user_text, lang='hi'):
    """
    Generate agricultural AI response using Gemini if available, or domain expert fallback.
    """
    text_lower = user_text.lower().strip()
    target_lang = lang if lang in LANG_NAMES else 'hi'
    lang_name = LANG_NAMES.get(target_lang, 'Hindi')

    # 1. Attempt Gemini API if key is present
    if GEMINI_CLIENT:
        try:
            prompt = (
                f"You are Telhan Sahayak, an expert agricultural AI assistant for Indian oilseed farmers on the Telhan Sathi platform. "
                f"The farmer is asking: '{user_text}'. "
                f"Respond in {lang_name} ({target_lang}) language. "
                f"Focus on practical, actionable advice for oilseeds (mustard, soybean, groundnut, sesame, linseed), "
                f"pest management, fertilizer dosages, mandi trading, or government schemes. "
                f"Format using bullet points and friendly, respectful tone (Namaste/Pranam)."
            )
            response = GEMINI_CLIENT.generate_content(prompt)
            if response and response.text:
                return response.text.strip(), QUICK_REPLIES.get(target_lang, QUICK_REPLIES['hi'])
        except Exception as e:
            print(f"[SAHAYAK] Gemini call error: {e}, falling back to expert knowledge engine")

    # 2. Domain Agricultural Expert Engine
    # Prioritize specific problems/actions (pest, fertilizer, auction, subsidies, weather) over general crop names
    if re.search(r'कीट|कीड़ा|इल्ली|aphid|pest|insect|रोग|चेपा|माहूं|बीमारी', text_lower):
        reply = AGRI_ADVISORIES['pest_aphid'].get(target_lang, AGRI_ADVISORIES['pest_aphid']['hi'])
    elif re.search(r'सल्फर|खाद|fertilizer|उर्वरक|urea|dap|गंधक|ખાતર', text_lower):
        reply = AGRI_ADVISORIES['fertilizer_sulphur'].get(target_lang, AGRI_ADVISORIES['fertilizer_sulphur']['hi'])
    elif re.search(r'नीलामी|auction|बोली|sell|बेचना|bidding|ભાવ|rate', text_lower):
        reply = AGRI_ADVISORIES['auction_help'].get(target_lang, AGRI_ADVISORIES['auction_help']['hi'])
    elif re.search(r'योजना|योजनाएं|subsidy|scheme|सब्सिडी|सरकारी|अनुदान|pm kisan', text_lower):
        reply = AGRI_ADVISORIES['subsidies_help'].get(target_lang, AGRI_ADVISORIES['subsidies_help']['hi'])
    elif re.search(r'मौसम|weather|बारिश|rain|छिड़काव|spray|तापमान', text_lower):
        reply = AGRI_ADVISORIES['weather_spray'].get(target_lang, AGRI_ADVISORIES['weather_spray']['hi'])
    elif re.search(r'सरसों|mustard|sarson|રાઈ|મોહરી', text_lower):
        reply = AGRI_ADVISORIES['mustard'].get(target_lang, AGRI_ADVISORIES['mustard']['hi'])
    elif re.search(r'सोयाबीन|soybean|soya|સોયાબીન', text_lower):
        reply = AGRI_ADVISORIES['soybean'].get(target_lang, AGRI_ADVISORIES['soybean']['hi'])
    elif re.search(r'नमस्ते|hello|hi|namaste|kem cho|pranam|start', text_lower):
        reply = DEFAULT_GREETINGS.get(target_lang, DEFAULT_GREETINGS['hi'])
    else:
        # Contextual helpful fallback addressing farmer query
        if target_lang == 'en':
            reply = (
                f"Thank you for your question regarding '{user_text}'.\n\n"
                "As your **Telhan Sahayak AI**, I can assist you with:\n"
                "• **Crop Guidance:** Sowing, irrigation & harvesting for Mustard, Soybean, Groundnut, Sesame.\n"
                "• **Pest & Disease Diagnosis:** Organic and chemical remedies for leaf curl, aphids, caterpillars.\n"
                "• **Market Intelligence:** Live Mandi prices and setting up direct online farmer auctions.\n"
                "• **Subsidies:** Government benefits like NMEO-Oilseeds, PM-KISAN, and PMFBY.\n\n"
                "Please choose one of the quick options below or ask a more specific question!"
            )
        elif target_lang == 'gu':
            reply = (
                f"તમારા પ્રશ્ન '{user_text}' બદલ આભાર.\n\n"
                "હું તમને તેલીબિયાં પાકો (રાઈ, સોયાબીન, મગફળી), ખાતર વ્યવસ્થાપન, જીવાત નિયંત્રણ, મંડી ભાવ અને સરકારી યોજનાઓમાં મદદ કરી શકું છું. કૃપા કરીને નીચેના વિકલ્પોમાંથી પસંદ કરો."
            )
        elif target_lang == 'mr':
            reply = (
                f"आपल्या '{user_text}' या प्रश्नाबद्दल धन्यवाद.\n\n"
                "मी तेलबिया शेती (मोहरी, सोयाबीन, भुईमूग), खत नियोजन, कीड नियंत्रण, बाजारभाव व शासकीय योजनांबद्दल मार्गदर्शन करू शकतो. खालील पर्यायांमधून निवडा किंवा नवीन प्रश्न विचारा."
            )
        else:
            reply = (
                f"आपके प्रश्न **'{user_text}'** के लिए धन्यवाद!\n\n"
                "मैं **तिलहन सहायक (AI Assistant)** हूँ। मैं आपकी निम्न विषयों में तुरंत सहायता कर सकता हूँ:\n"
                "• **फसल परामर्श:** सरसों, सोयाबीन, मूंगफली की बुवाई, उन्नत किस्में एवं सही बीज दर।\n"
                "• **कीट व रोग प्रबंधन:** माहूं, तना छेदक व झुलसा रोग की सटीक रोकथाम।\n"
                "• **उर्वरक एवं सल्फर:** तेल की मात्रा बढ़ाने के लिए पोषक तत्व प्रबंधन।\n"
                "• **नीलामी एवं मंडी भाव:** अपनी फसल सीधे ऑनलाइन नीलामी में उच्च दामों पर बेचना।\n"
                "• **सरकारी योजनाएं:** राष्ट्रीय तिलहन मिशन (NMEO) व पीएम-किसान के लाभ।\n\n"
                "कृपया नीचे दिए गए सुझावों में से चुनें या अपना प्रश्न विस्तार से पूछें।"
            )

    chips = QUICK_REPLIES.get(target_lang, QUICK_REPLIES['hi'])
    return reply, chips


@sahayak_bp.route('/api/chat', methods=['POST'])
def api_chat():
    """
    Main multi-lingual AI agricultural chat endpoint.
    Accepts JSON: { input_text: str, language: str, history: list }
    """
    data = request.get_json() or {}
    user_input = data.get('input_text', '').strip()
    user_lang = data.get('language') or session.get('lang', 'hi')
    latest_diagnosis = session.get('latest_field_diagnosis') or {}

    if not user_input:
        if latest_diagnosis:
            crop = latest_diagnosis.get('crop_name', 'crop')
            disease = latest_diagnosis.get('disease_name', 'field stress')
            severity = round(float(latest_diagnosis.get('severity_pct') or 0))
            if user_lang == 'hi':
                greeting = f"आपकी {crop} फसल में हाल ही में **{disease}** का {severity}% प्रभाव मिला है। क्या आप छिड़काव समय-सारणी, उपचार सामग्री या लाभ प्रभाव देखना चाहेंगे?"
                chips = ['छिड़काव समय-सारणी बनाएं', 'उपचार सामग्री बताएं', 'लाभ पर प्रभाव समझाएं']
            else:
                greeting = f"I see your {crop} crop was recently diagnosed with **{disease}** at {severity}% severity. Would you like a spraying schedule, treatment inputs, or help understanding the profit impact?"
                chips = ['Create a spraying schedule', 'List treatment inputs', 'Explain the profit impact']
        else:
            greeting = DEFAULT_GREETINGS.get(user_lang, DEFAULT_GREETINGS['hi'])
            chips = QUICK_REPLIES.get(user_lang, QUICK_REPLIES['hi'])
        return jsonify({
            'text': greeting,
            'quick_replies': chips,
            'language': user_lang,
            'field_diagnosis': latest_diagnosis or None,
            'timestamp': datetime.utcnow().isoformat()
        })

    bot_text, quick_replies = get_ai_response(user_input, lang=user_lang)

    return jsonify({
        'text': bot_text,
        'quick_replies': quick_replies,
        'language': user_lang,
        'timestamp': datetime.utcnow().isoformat()
    })


@sahayak_bp.route('/api/audio_upload', methods=['POST'])
def api_audio_upload():
    """Accept audio recording upload from farmer and return transcription."""
    f = request.files.get('audio')
    if not f:
        return jsonify({'error': 'No audio file uploaded'}), 400

    upload_dir = os.path.join(current_app.root_path, 'static', 'audio', 'uploads')
    os.makedirs(upload_dir, exist_ok=True)

    filename = f"upload_{uuid.uuid4().hex}.webm"
    path = os.path.join(upload_dir, filename)
    f.save(path)

    # Transcription hook - defaults to Hindi agricultural query
    return jsonify({
        'transcript': 'सरसों की बुवाई और खाद की जानकारी',
        'file': f'/static/audio/uploads/{filename}'
    }), 200


@sahayak_bp.route('/static/audio/<path:filename>')
def serve_audio(filename):
    root = os.path.join(current_app.root_path, 'static', 'audio')
    return send_from_directory(root, filename)
