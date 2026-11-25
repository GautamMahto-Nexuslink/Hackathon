"""Multilingual patient-reported complaints (as a patient would say them at registration).

Languages: en, hi (Hindi), hinglish (romanised Hindi-English), mr (Marathi), ta (Tamil),
bn (Bengali), te (Telugu). Each complaint carries an English rendering so a chatbot can
retrieve across languages.
"""
from __future__ import annotations

LANGS = ["en", "hi", "hinglish", "mr", "ta", "bn", "te"]
LANG_NAME = {"en": "English", "hi": "Hindi", "hinglish": "Hinglish", "mr": "Marathi", "ta": "Tamil", "bn": "Bengali", "te": "Telugu"}

#            en,                                   hi,                                      hinglish,                                 mr,                                         ta,                                          bn,                                       te
_P = {
    "abdominal_pain": ("abdominal pain", "पेट में दर्द हो रहा है", "pet mein dard ho raha hai", "पोटात दुखत आहे", "வயிறு வலிக்குது", "পেটে ব্যথা হচ্ছে", "కడుపు నొప్పిగా ఉంది"),
    "anxiety": ("constant worry and restlessness", "हर समय घबराहट और बेचैनी रहती है", "har time ghabrahat aur bechaini rehti hai", "सतत काळजी आणि अस्वस्थता वाटते", "எப்பவும் பதட்டமா இருக்கு", "সবসময় দুশ্চিন্তা আর অস্থির লাগে", "ఎప్పుడూ ఆందోళనగా ఉంది"),
    "back_pain": ("back pain", "कमर में दर्द है", "kamar mein dard hai", "कंबर दुखत आहे", "முதுகு வலிக்குது", "কোমরে ব্যথা হচ্ছে", "నడుము నొప్పిగా ఉంది"),
    "behaviour": ("child cannot sit still or concentrate at school", "बच्चा पढ़ाई में ध्यान नहीं लगा पाता और एक जगह नहीं बैठता", "bachcha padhai mein dhyan nahi laga pata, ek jagah nahi baithta", "मूल अभ्यासात लक्ष देत नाही आणि एका जागी बसत नाही", "குழந்தை ஒரு இடத்துல உட்கார மாட்டேங்குது, படிப்புல கவனம் இல்ல", "বাচ্চা পড়াশোনায় মন দিতে পারে না, এক জায়গায় বসে না", "పిల్లవాడు ఒక చోట కూర్చోడు, చదువుపై దృష్టి పెట్టడు"),
    "bleeding": ("abnormal bleeding", "असामान्य रक्तस्राव हो रहा है", "bleeding ho rahi hai", "असामान्य रक्तस्राव होत आहे", "அசாதாரணமா ரத்தம் போகுது", "অস্বাভাবিক রক্তপাত হচ্ছে", "అసాధారణంగా రక్తస్రావం అవుతోంది"),
    "breathlessness": ("breathlessness", "सांस लेने में तकलीफ़ हो रही है", "saans lene mein dikkat ho rahi hai", "श्वास घ्यायला त्रास होत आहे", "மூச்சு விட கஷ்டமா இருக்கு", "শ্বাস নিতে কষ্ট হচ্ছে", "ఊపిరి తీసుకోవడం కష్టంగా ఉంది"),
    "checkup": ("Routine health check-up", "रूटीन जाँच करवानी है", "routine checkup karwana hai", "नेहमीची तपासणी करायची आहे", "வழக்கமான பரிசோதனைக்கு வந்தேன்", "নিয়মিত চেকআপের জন্য এসেছি", "రెగ్యులర్ చెకప్ కోసం వచ్చాను"),
    "chest_pain": ("chest pain", "सीने में दर्द हो रहा है", "seene mein dard ho raha hai", "छातीत दुखत आहे", "நெஞ்சு வலிக்குது", "বুকে ব্যথা হচ্ছে", "ఛాతీలో నొప్పిగా ఉంది"),
    "cough": ("cough", "खांसी हो रही है", "khansi ho rahi hai", "खोकला येत आहे", "இருமல் இருக்கு", "কাশি হচ্ছে", "దగ్గు వస్తోంది"),
    "dizziness": ("dizziness", "चक्कर आ रहे हैं", "chakkar aa rahe hain", "चक्कर येत आहे", "தலை சுத்துது", "মাথা ঘুরছে", "తల తిరుగుతోంది"),
    "ear_pain": ("ear pain", "कान में दर्द है", "kaan mein dard hai", "कान दुखत आहे", "காது வலிக்குது", "কানে ব্যথা হচ্ছে", "చెవి నొప్పిగా ఉంది"),
    "fatigue": ("weakness and tiredness", "बहुत कमज़ोरी और थकान लग रही है", "bahut weakness aur thakaan lag rahi hai", "खूप अशक्तपणा आणि थकवा आहे", "ரொம்ப சோர்வா இருக்கு", "খুব দুর্বল আর ক্লান্ত লাগছে", "చాలా నీరసంగా ఉంది"),
    "fever": ("fever", "बुखार है", "bukhar hai", "ताप आहे", "காய்ச்சல் இருக்கு", "জ্বর হয়েছে", "జ్వరం ఉంది"),
    "followup": ("Follow-up visit for ongoing treatment", "दवाइयों का फ़ॉलो-अप है", "dawaiyon ka follow-up hai", "औषधांचा फॉलो-अप आहे", "மருந்து ஃபாலோ-அப்புக்கு வந்தேன்", "ওষুধের ফলো-আপের জন্য এসেছি", "మందుల ఫాలో-అప్ కోసం వచ్చాను"),
    "headache": ("headache", "सिर में बहुत दर्द है", "sar mein bahut dard hai", "डोकं खूप दुखत आहे", "தலை ரொம்ப வலிக்குது", "মাথা খুব ব্যথা করছে", "తల బాగా నొప్పిగా ఉంది"),
    "hearing": ("difficulty hearing", "कम सुनाई दे रहा है", "kam sunai de raha hai", "कमी ऐकू येत आहे", "காது சரியா கேக்கல", "কানে কম শুনছি", "చెవులు సరిగా వినిపించడం లేదు"),
    "injury": ("pain and swelling after an injury", "चोट लगने के बाद दर्द और सूजन है", "chot lagne ke baad dard aur sujan hai", "मार लागल्यानंतर दुखणे आणि सूज आहे", "அடிபட்ட பிறகு வலியும் வீக்கமும் இருக்கு", "চোট লাগার পর ব্যথা আর ফোলা", "దెబ్బ తగిలిన తర్వాత నొప్పి, వాపు ఉంది"),
    "irregular_periods": ("irregular periods", "पीरियड्स अनियमित हैं", "periods irregular hain", "मासिक पाळी अनियमित आहे", "மாதவிடாய் சரியா வரல", "পিরিয়ড অনিয়মিত হচ্ছে", "పీరియడ్స్ సక్రమంగా రావడం లేదు"),
    "joint_pain": ("joint pain", "जोड़ों में दर्द है", "joints mein dard hai", "सांधे दुखत आहेत", "மூட்டு வலி இருக்கு", "গাঁটে ব্যথা হচ্ছে", "కీళ్ల నొప్పులు ఉన్నాయి"),
    "low_mood": ("low mood and loss of interest", "मन उदास रहता है, किसी चीज़ में मन नहीं लगता", "mann udaas rehta hai, kisi cheez mein mann nahi lagta", "मन उदास असते, कशातही रस वाटत नाही", "மனசு சோர்வா இருக்கு, எதிலும் ஆர்வம் இல்ல", "মন খারাপ থাকে, কিছুতেই ভালো লাগে না", "మనసు బాగోలేదు, దేనిపైనా ఆసక్తి లేదు"),
    "lump": ("a lump", "एक गांठ है", "ek gaanth hai", "एक गाठ आहे", "ஒரு கட்டி இருக்கு", "একটা গাঁট হয়েছে", "ఒక గడ్డ ఉంది"),
    "memory": ("forgetfulness and confusion", "भूलने की समस्या और उलझन है", "bhoolne ki problem aur confusion hai", "विसरभोळेपणा आणि गोंधळ होतो", "மறதியும் குழப்பமும் இருக்கு", "ভুলে যাওয়া আর বিভ্রান্তি হচ্ছে", "మతిమరుపు, గందరగోళం ఉంది"),
    "nasal": ("blocked nose and sneezing", "नाक बंद है और छींकें आ रही हैं", "naak band hai aur chheenkein aa rahi hain", "नाक बंद आहे आणि शिंका येत आहेत", "மூக்கடைப்பும் தும்மலும் இருக்கு", "নাক বন্ধ আর হাঁচি হচ্ছে", "ముక్కు దిబ్బడ, తుమ్ములు వస్తున్నాయి"),
    "numbness": ("numbness and tingling", "हाथ-पैरों में झुनझुनी और सुन्नपन है", "haath-pair mein jhunjhuni aur sunnpan hai", "हातापायांना मुंग्या येतात आणि बधिरपणा आहे", "கை கால் மரத்துப் போகுது", "হাত-পা ঝিনঝিন করছে আর অবশ লাগছে", "చేతులు, కాళ్లు తిమ్మిరిగా ఉన్నాయి"),
    "palpitations": ("palpitations", "दिल की धड़कन तेज़ हो जाती है", "dil ki dhadkan tez ho jaati hai", "छातीत धडधड होते", "நெஞ்சு படபடக்குது", "বুক ধড়ফড় করছে", "గుండె దడగా ఉంది"),
    "pregnancy_check": ("Antenatal / pregnancy visit", "गर्भावस्था की जाँच के लिए आई हूँ", "pregnancy checkup ke liye aayi hoon", "गर्भारपणाच्या तपासणीसाठी आले आहे", "கர்ப்ப பரிசோதனைக்கு வந்தேன்", "গর্ভাবস্থার চেকআপের জন্য এসেছি", "గర్భం చెకప్ కోసం వచ్చాను"),
    "rash": ("itchy skin rash", "त्वचा पर दाने और खुजली है", "skin pe daane aur khujli hai", "अंगावर पुरळ आणि खाज आहे", "தோலில் அரிப்பும் தடிப்பும் இருக்கு", "চামড়ায় ফুসকুড়ি আর চুলকানি হচ্ছে", "చర్మంపై దద్దుర్లు, దురద ఉన్నాయి"),
    "seizure": ("fits / seizures", "दौरे पड़ रहे हैं", "daure pad rahe hain", "फिट्स येत आहेत", "வலிப்பு வருது", "খিঁচুনি হচ্ছে", "ఫిట్స్ వస్తున్నాయి"),
    "sleep": ("difficulty sleeping", "नींद नहीं आती", "neend nahi aati", "झोप लागत नाही", "தூக்கம் வரல", "ঘুম আসে না", "నిద్ర పట్టడం లేదు"),
    "sore_throat": ("sore throat", "गले में खराश और दर्द है", "gale mein kharash aur dard hai", "घसा खवखवतो आणि दुखतो", "தொண்டை வலிக்குது", "গলা ব্যথা করছে", "గొంతు నొప్పిగా ఉంది"),
    "swelling": ("swelling", "सूजन है", "sujan hai", "सूज आहे", "வீக்கம் இருக்கு", "ফোলা হয়েছে", "వాపు ఉంది"),
    "tremor": ("shaking of hands", "हाथ कांपते हैं", "haath kaanpte hain", "हात थरथरतात", "கை நடுங்குது", "হাত কাঁপছে", "చేతులు వణుకుతున్నాయి"),
    "urination": ("burning or difficulty while passing urine", "पेशाब में जलन और तकलीफ़ है", "peshab mein jalan hai", "लघवीला जळजळ होत आहे", "சிறுநீர் கழிக்கும்போது எரிச்சல் இருக்கு", "প্রস্রাবে জ্বালা করছে", "మూత్రంలో మంటగా ఉంది"),
    "vision": ("blurred vision", "धुंधला दिखाई देता है", "dhundhla dikhai deta hai", "अंधुक दिसत आहे", "கண் மங்கலா தெரியுது", "চোখে ঝাপসা দেখছি", "కంటి చూపు మసకగా ఉంది"),
    "vomiting": ("vomiting", "उल्टी हो रही है", "ulti ho rahi hai", "उलट्या होत आहेत", "வாந்தி வருது", "বমি হচ্ছে", "వాంతులు అవుతున్నాయి"),
    "weight_gain": ("weight gain", "वज़न बढ़ रहा है", "weight badh raha hai", "वजन वाढत आहे", "எடை கூடிக்கிட்டே போகுது", "ওজন বাড়ছে", "బరువు పెరుగుతోంది"),
    "weight_loss": ("weight loss", "वज़न कम हो रहा है", "weight kam ho raha hai", "वजन कमी होत आहे", "எடை குறைஞ்சுகிட்டே போகுது", "ওজন কমে যাচ্ছে", "బరువు తగ్గిపోతోంది"),
}
PHRASES = {k: dict(zip(LANGS, v)) for k, v in _P.items()}
NO_DURATION = {"checkup", "followup", "pregnancy_check"}

_DUR = {
    "days": {"en": "for {n} days", "hi": "{n} दिन से", "hinglish": "{n} din se", "mr": "{n} दिवसांपासून", "ta": "{n} நாளா", "bn": "{n} দিন ধরে", "te": "{n} రోజులుగా"},
    "weeks": {"en": "for {n} weeks", "hi": "{n} हफ़्तों से", "hinglish": "{n} hafte se", "mr": "{n} आठवड्यांपासून", "ta": "{n} வாரமா", "bn": "{n} সপ্তাহ ধরে", "te": "{n} వారాలుగా"},
    "months": {"en": "for {n} months", "hi": "{n} महीनों से", "hinglish": "{n} mahine se", "mr": "{n} महिन्यांपासून", "ta": "{n} மாசமா", "bn": "{n} মাস ধরে", "te": "{n} నెలలుగా"},
}
_END = {"en": ".", "hi": "।", "hinglish": ".", "mr": ".", "ta": ".", "bn": "।", "te": "."}

# preferred_language (patient_index) -> statement language codes and weights
STATEMENT_LANG = {
    "Hindi": {"hi": 0.6, "hinglish": 0.4}, "Marathi": {"mr": 0.8, "hinglish": 0.2}, "Tamil": {"ta": 1.0}, "Bengali": {"bn": 1.0},
    "Telugu": {"te": 1.0}, "English": {"en": 1.0}, "Kannada": {"en": 1.0}, "Gujarati": {"hinglish": 0.5, "en": 0.5},
    "Malayalam": {"en": 1.0}, "Punjabi": {"hinglish": 0.7, "en": 0.3}, "Urdu": {"hi": 0.5, "hinglish": 0.5},
}


def statement(keys: list[str], lang: str, n: int, unit: str = "days") -> tuple[str, str]:
    """Return (original_language_text, english_text) for up to two complaint keys."""
    keys = [k for k in keys if k in PHRASES][:2] or ["checkup"]
    if keys[0] in NO_DURATION:
        p = PHRASES[keys[0]]
        return p[lang] + _END[lang], p["en"] + "."
    joiner = {"en": " and ", "hi": " और ", "hinglish": " aur ", "mr": " आणि ", "ta": ", ", "bn": " আর ", "te": ", "}
    orig = joiner[lang].join(PHRASES[k][lang] for k in keys if k not in NO_DURATION)
    eng = " and ".join(PHRASES[k]["en"] for k in keys if k not in NO_DURATION)
    dur_o = _DUR[unit][lang].format(n=n)
    dur_e = _DUR[unit]["en"].format(n=n)
    if n == 1:
        dur_e = dur_e[:-1]          # "for 1 days" -> "for 1 day"
        if lang == "en":
            dur_o = dur_e
    if lang == "en":
        o = f"{orig[0].upper()}{orig[1:]} {dur_o}."
    else:
        o = f"{dur_o} {orig}{_END[lang]}"
    return o, f"{eng[0].upper()}{eng[1:]} {dur_e}."
