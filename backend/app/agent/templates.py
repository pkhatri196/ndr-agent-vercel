"""Every customer-facing sentence lives here, pre-approved, in 4 languages.

The agent never sends free-form LLM text. That is how we guarantee: correct script
(Devanagari / Tamil), consistent tone, and no promises of refunds or discounts.
"""
from __future__ import annotations

from datetime import date

LANGS = ("en", "hinglish", "hi", "ta")

SLOTS = {
    "en": {"morning": "morning (9am–12pm)", "afternoon": "afternoon (12–4pm)", "evening": "evening (4–8pm)"},
    "hinglish": {"morning": "subah (9–12)", "afternoon": "dopahar (12–4)", "evening": "shaam (4–8)"},
    "hi": {"morning": "सुबह (9–12)", "afternoon": "दोपहर (12–4)", "evening": "शाम (4–8)"},
    "ta": {"morning": "காலை (9–12)", "afternoon": "மதியம் (12–4)", "evening": "மாலை (4–8)"},
}
WEEKDAYS = {
    "en": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
    "hinglish": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    "hi": ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"],
    "ta": ["திங்கள்", "செவ்வாய்", "புதன்", "வியாழன்", "வெள்ளி", "சனி", "ஞாயிறு"],
}
MONTHS = {
    "en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
    "hinglish": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
    "hi": ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"],
    "ta": ["ஜன", "பிப்", "மார்ச்", "ஏப்", "மே", "ஜூன்", "ஜூலை", "ஆக", "செப்", "அக்", "நவ", "டிச"],
}


def fmt_date(d: date, lang: str) -> str:
    return f"{WEEKDAYS[lang][d.weekday()]}, {d.day} {MONTHS[lang][d.month - 1]}"


def fmt_slot(slot: str, lang: str) -> str:
    return SLOTS[lang].get(slot, slot)


T: dict[str, dict[str, str]] = {
    # ------------------------------------------------------------------ openers
    "opener_CUSTOMER_NOT_REACHABLE": {
        "en": "Hi {name}, this is Dellivery about your {brand} order ({awb}). Our courier couldn't reach you today. Do you still want it? Tell us a day (till {max_date}) and a time: morning, afternoon or evening.",
        "hinglish": "Namaste {name}, Dellivery se baat kar rahe hain, aapke {brand} order ({awb}) ke baare mein. Courier aap tak nahi pahunch paya. Kya aapko order abhi bhi chahiye? Din ({max_date} tak) aur time batayein: subah, dopahar ya shaam.",
        "hi": "नमस्ते {name}, हम Dellivery से हैं, आपके {brand} ऑर्डर ({awb}) के बारे में। कूरियर आपसे संपर्क नहीं कर पाया। क्या आपको ऑर्डर अब भी चाहिए? दिन ({max_date} तक) और समय बताइए: सुबह, दोपहर या शाम।",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({awb}) பற்றி Dellivery-இலிருந்து பேசுகிறோம். கூரியர் உங்களைத் தொடர்பு கொள்ள முடியவில்லை. ஆர்டர் இன்னும் வேண்டுமா? நாள் ({max_date} வரை) மற்றும் நேரம் சொல்லுங்கள்: காலை, மதியம் அல்லது மாலை.",
    },
    "opener_ADDRESS_ISSUE": {
        "en": "Hi {name}, this is Dellivery about your {brand} order ({awb}). Our courier couldn't find your address. Please send your full address: house/flat number, street, a nearby landmark and the 6-digit pincode.",
        "hinglish": "Namaste {name}, Dellivery se, aapke {brand} order ({awb}) ke baare mein. Courier ko aapka address nahi mila. Poora address bhejiye: ghar/flat number, gali, paas ka landmark aur 6-digit pincode.",
        "hi": "नमस्ते {name}, हम Dellivery से हैं, आपके {brand} ऑर्डर ({awb}) के बारे में। कूरियर को आपका पता नहीं मिला। कृपया पूरा पता भेजिए: मकान/फ्लैट नंबर, गली, पास का लैंडमार्क और 6 अंकों का पिनकोड।",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({awb}) பற்றி Dellivery-இலிருந்து பேசுகிறோம். கூரியரால் உங்கள் முகவரியைக் கண்டுபிடிக்க முடியவில்லை. முழு முகவரியை அனுப்புங்கள்: வீடு/பிளாட் எண், தெரு, அருகிலுள்ள அடையாளம் மற்றும் 6 இலக்க பின்கோடு.",
    },
    "opener_FUTURE_DELIVERY_REQUESTED": {
        "en": "Hi {name}, this is Dellivery about your {brand} order ({awb}). You asked us to deliver later. Which day (till {max_date}) and time suits you: morning, afternoon or evening?",
        "hinglish": "Namaste {name}, Dellivery se, aapke {brand} order ({awb}) ke baare mein. Aapne baad mein delivery ke liye kaha tha. Kaunsa din ({max_date} tak) aur time theek rahega: subah, dopahar ya shaam?",
        "hi": "नमस्ते {name}, हम Dellivery से हैं, आपके {brand} ऑर्डर ({awb}) के बारे में। आपने बाद में डिलीवरी के लिए कहा था। कौन सा दिन ({max_date} तक) और समय ठीक रहेगा: सुबह, दोपहर या शाम?",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({awb}) பற்றி Dellivery-இலிருந்து பேசுகிறோம். பின்னர் டெலிவரி செய்யச் சொன்னீர்கள். எந்த நாள் ({max_date} வரை), எந்த நேரம் வசதி: காலை, மதியம் அல்லது மாலை?",
    },
    "opener_CUSTOMER_REFUSED": {
        "en": "Hi {name}, this is Dellivery about your {brand} order ({awb}). The delivery was not accepted today. Was there a problem? We can deliver again on a day that suits you, or, if you don't want the order, we will cancel and return it.",
        "hinglish": "Namaste {name}, Dellivery se, aapke {brand} order ({awb}) ke baare mein. Aaj delivery accept nahi hui. Koi problem thi? Hum aapke hisaab se dobara delivery kar sakte hain, ya agar order nahi chahiye to cancel karke wapas bhej denge.",
        "hi": "नमस्ते {name}, हम Dellivery से हैं, आपके {brand} ऑर्डर ({awb}) के बारे में। आज डिलीवरी स्वीकार नहीं हुई। कोई समस्या थी? हम आपकी सुविधा से दोबारा डिलीवरी कर सकते हैं, या ऑर्डर नहीं चाहिए तो रद्द करके वापस भेज देंगे।",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({awb}) பற்றி Dellivery-இலிருந்து பேசுகிறோம். இன்று டெலிவரி ஏற்கப்படவில்லை. ஏதேனும் பிரச்சனையா? உங்களுக்கு வசதியான நாளில் மீண்டும் டெலிவரி செய்யலாம், அல்லது ஆர்டர் வேண்டாம் என்றால் ரத்து செய்து திருப்பி அனுப்புவோம்.",
    },
    "opener_COD_NOT_READY": {
        "en": "Hi {name}, this is Dellivery about your {brand} order ({awb}, ₹{amount} cash on delivery). Cash wasn't ready today, no problem. You can pay online instead (we'll send a secure payment link), or pick a new day for cash delivery.",
        "hinglish": "Namaste {name}, Dellivery se, aapke {brand} order ({awb}, ₹{amount} COD) ke baare mein. Aaj cash ready nahi tha, koi baat nahi. Aap online pay kar sakte hain (hum secure payment link bhejenge), ya cash ke liye naya din chun sakte hain.",
        "hi": "नमस्ते {name}, हम Dellivery से हैं, आपके {brand} ऑर्डर ({awb}, ₹{amount} कैश ऑन डिलीवरी) के बारे में। आज नकद तैयार नहीं था, कोई बात नहीं। आप ऑनलाइन भुगतान कर सकते हैं (हम सुरक्षित पेमेंट लिंक भेजेंगे), या नकद के लिए नया दिन चुन सकते हैं।",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({awb}, ₹{amount} கேஷ் ஆன் டெலிவரி) பற்றி Dellivery-இலிருந்து பேசுகிறோம். இன்று பணம் தயாராக இல்லை, பரவாயில்லை. ஆன்லைனில் செலுத்தலாம் (பாதுகாப்பான பேமெண்ட் லிங்க் அனுப்புவோம்), அல்லது பணத்துடன் டெலிவரிக்கு புதிய நாளைத் தேர்ந்தெடுக்கலாம்.",
    },
    # The one message sent outside the chat (SMS / WhatsApp click-to-chat) with the link to the web chat.
    "chat_link": {
        "en": "Hi {name}, Dellivery here. We couldn't deliver your {brand} order ({awb}) today. Pick a new time or fix the address in 1 minute: {link}",
        "hinglish": "Namaste {name}, Dellivery se. Aapka {brand} order ({awb}) aaj deliver nahi ho paya. 1 minute mein naya time ya address chunein: {link}",
        "hi": "नमस्ते {name}, Dellivery से। आपका {brand} ऑर्डर ({awb}) आज डिलीवर नहीं हो पाया। 1 मिनट में नया समय या पता चुनें: {link}",
        "ta": "வணக்கம் {name}, Dellivery-இலிருந்து. உங்கள் {brand} ஆர்டர் ({awb}) இன்று டெலிவரி செய்ய முடியவில்லை. 1 நிமிடத்தில் புதிய நேரம் அல்லது முகவரியைத் தேர்ந்தெடுங்கள்: {link}",
    },
    "reminder_link": {
        "en": "Reminder from Dellivery: your {brand} order ({awb}) is still waiting. Choose a delivery time or fix the address here: {link}",
        "hinglish": "Dellivery se reminder: aapka {brand} order ({awb}) abhi bhi wait kar raha hai. Delivery ka time ya address yahan chunein: {link}",
        "hi": "Dellivery से रिमाइंडर: आपका {brand} ऑर्डर ({awb}) अभी भी इंतज़ार में है। डिलीवरी का समय या पता यहाँ चुनें: {link}",
        "ta": "Dellivery நினைவூட்டல்: உங்கள் {brand} ஆர்டர் ({awb}) இன்னும் காத்திருக்கிறது. டெலிவரி நேரம் அல்லது முகவரியை இங்கே தேர்ந்தெடுங்கள்: {link}",
    },
    "stop_hint": {
        "en": "(Reply STOP to stop messages.)",
        "hinglish": "(Message band karne ke liye STOP likhein.)",
        "hi": "(संदेश बंद करने के लिए STOP लिखें।)",
        "ta": "(செய்திகளை நிறுத்த STOP என அனுப்புங்கள்.)",
    },
    # ------------------------------------------------------------- re-attempt
    "ask_day_slot": {
        "en": "Sure. Which day (till {max_date}, no Sundays) and which time: morning, afternoon or evening?",
        "hinglish": "Zaroor. Kaunsa din ({max_date} tak, Sunday nahi) aur kaunsa time: subah, dopahar ya shaam?",
        "hi": "ज़रूर। कौन सा दिन ({max_date} तक, रविवार नहीं) और कौन सा समय: सुबह, दोपहर या शाम?",
        "ta": "சரி. எந்த நாள் ({max_date} வரை, ஞாயிறு இல்லை), எந்த நேரம்: காலை, மதியம் அல்லது மாலை?",
    },
    "ask_slot": {
        "en": "{date} works. Which time: morning, afternoon or evening?",
        "hinglish": "{date} theek hai. Kaunsa time: subah, dopahar ya shaam?",
        "hi": "{date} ठीक है। कौन सा समय: सुबह, दोपहर या शाम?",
        "ta": "{date} சரி. எந்த நேரம்: காலை, மதியம் அல்லது மாலை?",
    },
    "ask_day": {
        "en": "Got it, {slot}. Which day? Options: {options}.",
        "hinglish": "Theek hai, {slot}. Kaunsa din? Options: {options}.",
        "hi": "ठीक है, {slot}। कौन सा दिन? विकल्प: {options}।",
        "ta": "சரி, {slot}. எந்த நாள்? விருப்பங்கள்: {options}.",
    },
    "sunday": {
        "en": "Sorry, we don't deliver on Sundays. The nearest day is {date}. Shall I book {date}, {slot}?",
        "hinglish": "Maaf kijiye, Sunday ko delivery nahi hoti. Sabse paas ka din {date} hai. Kya {date}, {slot} book kar doon?",
        "hi": "क्षमा करें, रविवार को डिलीवरी नहीं होती। सबसे नज़दीकी दिन {date} है। क्या {date}, {slot} बुक कर दूँ?",
        "ta": "மன்னிக்கவும், ஞாயிறு டெலிவரி இல்லை. அருகிலுள்ள நாள் {date}. {date}, {slot} பதிவு செய்யட்டுமா?",
    },
    "out_of_window": {
        "en": "Sorry, we can only re-deliver until {max_date}. The closest day is {date}. Shall I book {date}, {slot}?",
        "hinglish": "Maaf kijiye, dobara delivery sirf {max_date} tak ho sakti hai. Sabse paas ka din {date} hai. Kya {date}, {slot} book kar doon?",
        "hi": "क्षमा करें, दोबारा डिलीवरी केवल {max_date} तक हो सकती है। सबसे नज़दीकी दिन {date} है। क्या {date}, {slot} बुक कर दूँ?",
        "ta": "மன்னிக்கவும், {max_date} வரை மட்டுமே மீண்டும் டெலிவரி செய்ய முடியும். அருகிலுள்ள நாள் {date}. {date}, {slot} பதிவு செய்யட்டுமா?",
    },
    "confirm_reattempt": {
        "en": "To confirm: we'll deliver on {date}, {slot}. Is that correct? (Yes/No)",
        "hinglish": "Confirm kar dein: delivery {date}, {slot} mein hogi. Sahi hai? (Haan/Nahi)",
        "hi": "पुष्टि करें: डिलीवरी {date}, {slot} में होगी। क्या यह सही है? (हाँ/नहीं)",
        "ta": "உறுதிப்படுத்துங்கள்: {date}, {slot} டெலிவரி செய்வோம். சரியா? (ஆம்/இல்லை)",
    },
    "done_reattempt": {
        "en": "Done ✅ Your delivery is scheduled for {date}, {slot}. Please keep your phone reachable. Thank you!",
        "hinglish": "Ho gaya ✅ Aapki delivery {date}, {slot} ke liye schedule ho gayi hai. Phone on rakhiyega. Dhanyavaad!",
        "hi": "हो गया ✅ आपकी डिलीवरी {date}, {slot} के लिए तय हो गई है। कृपया फ़ोन चालू रखें। धन्यवाद!",
        "ta": "முடிந்தது ✅ உங்கள் டெலிவரி {date}, {slot} திட்டமிடப்பட்டுள்ளது. தயவுசெய்து போனை ஆன் செய்து வைத்திருங்கள். நன்றி!",
    },
    "already_booked": {
        "en": "Your delivery is already booked for {date}, {slot}. To change it, our team will help you; I've passed your message to them.",
        "hinglish": "Aapki delivery pehle se {date}, {slot} ke liye book hai. Badalne ke liye hamari team aapki madad karegi; maine unhe bata diya hai.",
        "hi": "आपकी डिलीवरी पहले से {date}, {slot} के लिए बुक है। बदलने के लिए हमारी टीम आपकी मदद करेगी; मैंने उन्हें बता दिया है।",
        "ta": "உங்கள் டெலிவரி ஏற்கனவே {date}, {slot} பதிவு செய்யப்பட்டுள்ளது. மாற்ற எங்கள் குழு உதவும்; அவர்களிடம் தெரிவித்துவிட்டேன்.",
    },
    # ---------------------------------------------------------------- address
    "ask_address_missing": {
        "en": "Thanks. I still need: {missing}. Please send it.",
        "hinglish": "Shukriya. Abhi bhi chahiye: {missing}. Please bhejiye.",
        "hi": "धन्यवाद। अभी भी चाहिए: {missing}। कृपया भेजिए।",
        "ta": "நன்றி. இன்னும் தேவை: {missing}. தயவுசெய்து அனுப்புங்கள்.",
    },
    "part_line1": {"en": "house/flat number and street", "hinglish": "ghar/flat number aur gali", "hi": "मकान/फ्लैट नंबर और गली", "ta": "வீடு/பிளாட் எண் மற்றும் தெரு"},
    "part_landmark": {"en": "a nearby landmark", "hinglish": "paas ka landmark", "hi": "पास का लैंडमार्क", "ta": "அருகிலுள்ள அடையாளம்"},
    "part_pincode": {"en": "6-digit pincode", "hinglish": "6-digit pincode", "hi": "6 अंकों का पिनकोड", "ta": "6 இலக்க பின்கோடு"},
    "pincode_invalid": {
        "en": "The pincode {pin} doesn't look right; a pincode has 6 digits. Could you send the correct pincode?",
        "hinglish": "Pincode {pin} sahi nahi lag raha, pincode 6 digit ka hota hai. Kya aap sahi pincode bhej sakte hain?",
        "hi": "पिनकोड {pin} सही नहीं लग रहा, पिनकोड 6 अंकों का होता है। क्या आप सही पिनकोड भेज सकते हैं?",
        "ta": "பின்கோடு {pin} சரியாக இல்லை; பின்கோடு 6 இலக்கங்கள் கொண்டது. சரியான பின்கோடை அனுப்ப முடியுமா?",
    },
    "pincode_not_serviceable": {
        "en": "Sorry, we don't deliver to pincode {pin} yet. Could you check the pincode and send it again?",
        "hinglish": "Maaf kijiye, pincode {pin} par abhi delivery nahi hoti. Pincode check karke dobara bhejiye?",
        "hi": "क्षमा करें, पिनकोड {pin} पर अभी डिलीवरी नहीं होती। कृपया पिनकोड जाँचकर दोबारा भेजिए।",
        "ta": "மன்னிக்கவும், பின்கோடு {pin}-க்கு இப்போது டெலிவரி இல்லை. பின்கோடைச் சரிபார்த்து மீண்டும் அனுப்புங்கள்.",
    },
    "confirm_address": {
        "en": "To confirm, the new address is: {line1}, landmark: {landmark}, {city} - {pincode}. Is that correct? (Yes/No)",
        "hinglish": "Confirm kar dein, naya address: {line1}, landmark: {landmark}, {city} - {pincode}. Sahi hai? (Haan/Nahi)",
        "hi": "पुष्टि करें, नया पता: {line1}, लैंडमार्क: {landmark}, {city} - {pincode}। क्या यह सही है? (हाँ/नहीं)",
        "ta": "உறுதிப்படுத்துங்கள், புதிய முகவரி: {line1}, அடையாளம்: {landmark}, {city} - {pincode}. சரியா? (ஆம்/இல்லை)",
    },
    "done_address": {
        "en": "Done ✅ Your address is updated. The courier will deliver to the new address on the next attempt. Thank you!",
        "hinglish": "Ho gaya ✅ Aapka address update ho gaya hai. Agli baar courier naye address par delivery karega. Dhanyavaad!",
        "hi": "हो गया ✅ आपका पता अपडेट हो गया है। अगली बार कूरियर नए पते पर डिलीवरी करेगा। धन्यवाद!",
        "ta": "முடிந்தது ✅ உங்கள் முகவரி புதுப்பிக்கப்பட்டது. அடுத்த முறை கூரியர் புதிய முகவரிக்கு டெலிவரி செய்வார். நன்றி!",
    },
    # ---------------------------------------------------------------- prepaid
    "confirm_prepaid": {
        "en": "Sure. I'll switch this order to online payment and you'll get a secure payment link by SMS. Shall I go ahead? (Yes/No)",
        "hinglish": "Zaroor. Main is order ko online payment par switch kar deta hoon, aapko SMS par secure payment link milega. Kar doon? (Haan/Nahi)",
        "hi": "ज़रूर। मैं इस ऑर्डर को ऑनलाइन भुगतान पर बदल देता हूँ, आपको SMS पर सुरक्षित पेमेंट लिंक मिलेगा। क्या मैं आगे बढ़ूँ? (हाँ/नहीं)",
        "ta": "சரி. இந்த ஆர்டரை ஆன்லைன் பேமெண்ட்டுக்கு மாற்றுகிறேன், SMS மூலம் பாதுகாப்பான பேமெண்ட் லிங்க் வரும். தொடரட்டுமா? (ஆம்/இல்லை)",
    },
    "done_prepaid": {
        "en": "Done ✅ The order is switched to online payment. The payment link has been sent to your phone. After you pay, the courier will deliver without cash. Thank you!",
        "hinglish": "Ho gaya ✅ Order online payment par switch ho gaya. Payment link aapke phone par bhej diya gaya hai. Pay karne ke baad courier bina cash ke delivery karega. Dhanyavaad!",
        "hi": "हो गया ✅ ऑर्डर ऑनलाइन भुगतान पर बदल दिया गया है। पेमेंट लिंक आपके फ़ोन पर भेज दिया गया है। भुगतान के बाद कूरियर बिना नकद के डिलीवरी करेगा। धन्यवाद!",
        "ta": "முடிந்தது ✅ ஆர்டர் ஆன்லைன் பேமெண்ட்டுக்கு மாற்றப்பட்டது. பேமெண்ட் லிங்க் உங்கள் போனுக்கு அனுப்பப்பட்டது. செலுத்திய பிறகு கூரியர் பணமின்றி டெலிவரி செய்வார். நன்றி!",
    },
    # -------------------------------------------------------------------- rto
    "confirm_rto": {
        "en": "Understood. Shall I cancel this delivery and return the order to the seller? (Yes/No)",
        "hinglish": "Samajh gaya. Kya main yeh delivery cancel karke order seller ko wapas bhej doon? (Haan/Nahi)",
        "hi": "समझ गया। क्या मैं यह डिलीवरी रद्द करके ऑर्डर विक्रेता को वापस भेज दूँ? (हाँ/नहीं)",
        "ta": "புரிந்தது. இந்த டெலிவரியை ரத்து செய்து ஆர்டரை விற்பனையாளருக்குத் திருப்பி அனுப்பட்டுமா? (ஆம்/இல்லை)",
    },
    "done_rto": {
        "en": "Done. The order is cancelled and will be returned to the seller. Thank you for letting us know.",
        "hinglish": "Ho gaya. Order cancel ho gaya hai aur seller ko wapas bheja jayega. Batane ke liye dhanyavaad.",
        "hi": "हो गया। ऑर्डर रद्द हो गया है और विक्रेता को वापस भेजा जाएगा। बताने के लिए धन्यवाद।",
        "ta": "முடிந்தது. ஆர்டர் ரத்து செய்யப்பட்டது, விற்பனையாளருக்குத் திருப்பி அனுப்பப்படும். தெரிவித்ததற்கு நன்றி.",
    },
    "keep_order": {
        "en": "Great, we'll keep your order. {next}",
        "hinglish": "Badhiya, aapka order rakhte hain. {next}",
        "hi": "बढ़िया, आपका ऑर्डर रखते हैं। {next}",
        "ta": "நல்லது, உங்கள் ஆர்டரை வைத்திருக்கிறோம். {next}",
    },
    # ------------------------------------------------------------ edge cases
    "no_promise": {
        "en": "I'm sorry, I can't offer any discount, refund or free delivery; the price is set by the seller. What I can do: deliver again on a day that suits you, switch to online payment, or cancel and return the order. What would you like?",
        "hinglish": "Maaf kijiye, main koi discount, refund ya free delivery offer nahi kar sakta; price seller tay karta hai. Main yeh kar sakta hoon: aapke hisaab se dobara delivery, online payment, ya order cancel karke wapas. Aap kya chahenge?",
        "hi": "क्षमा करें, मैं कोई छूट, रिफंड या मुफ़्त डिलीवरी नहीं दे सकता; कीमत विक्रेता तय करता है। मैं यह कर सकता हूँ: आपकी सुविधा से दोबारा डिलीवरी, ऑनलाइन भुगतान, या ऑर्डर रद्द करके वापस। आप क्या चाहेंगे?",
        "ta": "மன்னிக்கவும், எந்த தள்ளுபடியும் பணத்தைத் திருப்பித் தருவதும் இலவச டெலிவரியும் வழங்க முடியாது; விலையை விற்பனையாளர் நிர்ணயிக்கிறார். நான் செய்யக்கூடியது: உங்களுக்கு வசதியான நாளில் மீண்டும் டெலிவரி, ஆன்லைன் பேமெண்ட், அல்லது ஆர்டரை ரத்து செய்து திருப்பி அனுப்புதல். எது வேண்டும்?",
    },
    "redirect": {
        "en": "I can only help with your delivery here. {question}",
        "hinglish": "Main yahan sirf aapki delivery mein madad kar sakta hoon. {question}",
        "hi": "मैं यहाँ केवल आपकी डिलीवरी में मदद कर सकता हूँ। {question}",
        "ta": "இங்கே உங்கள் டெலிவரிக்கு மட்டுமே உதவ முடியும். {question}",
    },
    "q_CUSTOMER_NOT_REACHABLE": {
        "en": "When should we deliver your order? Tell us a day and morning, afternoon or evening.",
        "hinglish": "Aapka order kab deliver karein? Din aur subah, dopahar ya shaam batayein.",
        "hi": "आपका ऑर्डर कब डिलीवर करें? दिन और सुबह, दोपहर या शाम बताइए।",
        "ta": "உங்கள் ஆர்டரை எப்போது டெலிவரி செய்யலாம்? நாள் மற்றும் காலை, மதியம் அல்லது மாலை சொல்லுங்கள்.",
    },
    "q_FUTURE_DELIVERY_REQUESTED": {
        "en": "Which day and time should we deliver your order?",
        "hinglish": "Order kis din aur kis time deliver karein?",
        "hi": "ऑर्डर किस दिन और किस समय डिलीवर करें?",
        "ta": "எந்த நாள், எந்த நேரம் டெலிவரி செய்யலாம்?",
    },
    "q_ADDRESS_ISSUE": {
        "en": "Please send your full address with house number, landmark and 6-digit pincode.",
        "hinglish": "Please ghar number, landmark aur 6-digit pincode ke saath poora address bhejiye.",
        "hi": "कृपया मकान नंबर, लैंडमार्क और 6 अंकों के पिनकोड के साथ पूरा पता भेजिए।",
        "ta": "வீட்டு எண், அடையாளம் மற்றும் 6 இலக்க பின்கோடுடன் முழு முகவரியை அனுப்புங்கள்.",
    },
    "q_CUSTOMER_REFUSED": {
        "en": "Would you like us to deliver again, or should we cancel and return the order?",
        "hinglish": "Kya hum dobara delivery karein, ya order cancel karke wapas bhej dein?",
        "hi": "क्या हम दोबारा डिलीवरी करें, या ऑर्डर रद्द करके वापस भेज दें?",
        "ta": "மீண்டும் டெலிவரி செய்யவா, அல்லது ஆர்டரை ரத்து செய்து திருப்பி அனுப்பவா?",
    },
    "q_COD_NOT_READY": {
        "en": "Would you like to pay online (we'll send a link), or pick a new day for cash delivery?",
        "hinglish": "Kya aap online pay karna chahenge (hum link bhejenge), ya cash ke liye naya din chunenge?",
        "hi": "क्या आप ऑनलाइन भुगतान करना चाहेंगे (हम लिंक भेजेंगे), या नकद के लिए नया दिन चुनेंगे?",
        "ta": "ஆன்லைனில் செலுத்த விரும்புகிறீர்களா (லிங்க் அனுப்புவோம்), அல்லது பணத்துடன் டெலிவரிக்கு புதிய நாள் வேண்டுமா?",
    },
    "abuse_close": {
        "en": "I'm sorry for the trouble. I won't message you further about this. If you need help with the order, our support team is available at the Dellivery helpline. Take care.",
        "hinglish": "Pareshani ke liye maafi chahte hain. Is baare mein aapko aur message nahi karenge. Order mein madad chahiye to Dellivery helpline par hamari support team se baat kar sakte hain. Dhanyavaad.",
        "hi": "असुविधा के लिए क्षमा चाहते हैं। इस बारे में आपको और संदेश नहीं भेजेंगे। ऑर्डर में मदद चाहिए तो Dellivery हेल्पलाइन पर हमारी सपोर्ट टीम से बात कर सकते हैं। धन्यवाद।",
        "ta": "சிரமத்திற்கு மன்னிக்கவும். இது குறித்து மேலும் செய்தி அனுப்ப மாட்டோம். ஆர்டரில் உதவி தேவைப்பட்டால் Dellivery உதவி எண்ணில் எங்கள் ஆதரவுக் குழுவைத் தொடர்பு கொள்ளலாம். நன்றி.",
    },
    "optout": {
        "en": "You're unsubscribed. We won't send you any more messages.",
        "hinglish": "Aapko unsubscribe kar diya gaya hai. Ab aapko koi message nahi bhejenge.",
        "hi": "आपको अनसब्सक्राइब कर दिया गया है। अब आपको कोई संदेश नहीं भेजा जाएगा।",
        "ta": "நீங்கள் விலகிவிட்டீர்கள். இனி உங்களுக்கு எந்தச் செய்தியும் அனுப்ப மாட்டோம்.",
    },
    "reminder": {
        "en": "Hi {name}, just a reminder about your {brand} order ({awb}). Reply here so we can deliver it. {question}",
        "hinglish": "Namaste {name}, aapke {brand} order ({awb}) ke liye ek reminder. Reply kijiye taaki hum delivery kar sakein. {question}",
        "hi": "नमस्ते {name}, आपके {brand} ऑर्डर ({awb}) के लिए एक रिमाइंडर। कृपया जवाब दें ताकि हम डिलीवरी कर सकें। {question}",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({awb}) பற்றிய நினைவூட்டல். டெலிவரி செய்ய பதில் அனுப்புங்கள். {question}",
    },
    "clarify": {
        "en": "Sorry, I didn't get that. {question}",
        "hinglish": "Maaf kijiye, samajh nahi aaya. {question}",
        "hi": "क्षमा करें, समझ नहीं आया। {question}",
        "ta": "மன்னிக்கவும், புரியவில்லை. {question}",
    },
    "what_change": {
        "en": "No problem. What should I change? {question}",
        "hinglish": "Koi baat nahi. Kya badlna hai? {question}",
        "hi": "कोई बात नहीं। क्या बदलना है? {question}",
        "ta": "பரவாயில்லை. எதை மாற்ற வேண்டும்? {question}",
    },
    "handoff": {
        "en": "I'm connecting you to our delivery team; they'll reply here shortly.",
        "hinglish": "Main aapko hamari delivery team se jod raha hoon; woh jaldi yahin reply karenge.",
        "hi": "मैं आपको हमारी डिलीवरी टीम से जोड़ रहा हूँ; वे जल्द ही यहीं जवाब देंगे।",
        "ta": "உங்களை எங்கள் டெலிவரி குழுவுடன் இணைக்கிறேன்; அவர்கள் விரைவில் இங்கே பதிலளிப்பார்கள்.",
    },
    "write_failed": {
        "en": "Thanks, I've noted it. Our system is slow right now, so our team will finish the update and confirm with you shortly.",
        "hinglish": "Shukriya, maine note kar liya hai. Abhi system slow hai, hamari team update poora karke jaldi confirm karegi.",
        "hi": "धन्यवाद, मैंने नोट कर लिया है। अभी सिस्टम धीमा है, हमारी टीम अपडेट पूरा करके जल्द पुष्टि करेगी।",
        "ta": "நன்றி, குறித்துக்கொண்டேன். இப்போது சிஸ்டம் மெதுவாக உள்ளது, எங்கள் குழு புதுப்பித்து விரைவில் உறுதிப்படுத்தும்.",
    },
    "after_close": {
        "en": "This request is already completed. If you need anything else, our support team can help.",
        "hinglish": "Yeh request pehle hi poori ho chuki hai. Aur kuch chahiye to hamari support team madad karegi.",
        "hi": "यह अनुरोध पहले ही पूरा हो चुका है। और कुछ चाहिए तो हमारी सपोर्ट टीम मदद करेगी।",
        "ta": "இந்தக் கோரிக்கை ஏற்கனவே முடிந்தது. வேறு ஏதாவது தேவைப்பட்டால் எங்கள் ஆதரவுக் குழு உதவும்.",
    },
    "thanks_reply": {
        "en": "You're welcome! Have a good day.",
        "hinglish": "Aapka swagat hai! Aapka din shubh ho.",
        "hi": "आपका स्वागत है! आपका दिन शुभ हो।",
        "ta": "நன்றி! இனிய நாள் ஆகட்டும்.",
    },
}


def render(key: str, lang: str, **kw) -> str:
    lang = lang if lang in LANGS else "en"
    tpl = T[key].get(lang) or T[key]["en"]
    return tpl.format(**kw)
