"""Bilingual aliases for the official Agmarknet crop and UP district catalogue.

These are data, not parser rules: callers can use Hindi, Hindi in Latin script,
or the official English label.  Entries are applied only when their canonical
official option is present in the current live Agmarknet selector.
"""

CROP_ALIASES = {
    "Bajra": ("बाजरा", "bajra", "pearl millet"), "Barley": ("जौ", "jau"),
    "Cotton": ("कपास", "रुई", "kapas", "rui"),
    "Groundnut": ("मूंगफली", "मूंगफली", "mungfali", "moongfali", "peanut"),
    "Jowar": ("ज्वार", "jowar", "sorghum", "milo"), "Jute": ("जूट", "jute"),
    "Maize": ("मक्का", "makka", "corn"), "Masoor": ("मसूर", "masoor"),
    "Moong": ("मूंग", "moong", "green gram", "mung bean"), "Mustard": ("सरसों", "sarson", "rapeseed"),
    "Onion": ("प्याज", "प्याज़", "pyaz", "pyaaz", "pyaj"),
    "Paddy": ("धान", "dhan", "rice"), "Potato": ("आलू", "aloo", "aalu"),
    "Ragi": ("रागी", "मंडुआ", "ragi", "mandua", "finger millet"), "Safflower": ("कुसुम", "kusum", "saffron thistle"),
    "Sesamum": ("तिल", "til", "sesame"), "Soyabean": ("सोयाबीन", "soyabean", "soybean"),
    "Tomato": ("टमाटर", "tamatar", "tomato"), "Tur": ("अरहर", "तूर", "arhar", "tur", "pigeon pea"),
    "Urad": ("उड़द", "उरद", "urad", "black gram"), "Wheat": ("गेहूं", "गेहूँ", "gehu", "gehun"),
}

DISTRICT_ALIASES = {
    "Agra": ("आगरा",), "Aligarh": ("अलीगढ़",), "Ambedkarnagar": ("अम्बेडकर नगर", "अंबेडकर नगर"),
    "Amethi": ("अमेठी",), "Amroha": ("अमरोहा",), "Auraiya": ("औरैया",), "Ayodhya": ("अयोध्या",),
    "Azamgarh": ("आजमगढ़",), "Badaun": ("बदायूं", "बदायूँ"), "Baghpat": ("बागपत",),
    "Bahraich": ("बहराइच",), "Ballia": ("बलिया",), "Balrampur": ("बलरामपुर",), "Banda": ("बांदा",),
    "Barabanki": ("बाराबंकी",), "Bareilly": ("बरेली",), "Basti": ("बस्ती",),
    "Bhadohi(Sant Ravi Nagar)": ("भदोही", "संत रविदास नगर"), "Bijnor": ("बिजनौर",),
    "Bulandshahar": ("बुलंदशहर",), "Chandauli": ("चंदौली",), "Chitrakut": ("चित्रकूट",),
    "Deoria": ("देवरिया",), "Etah": ("एटा",), "Etawah": ("इटावा",), "Farukhabad": ("फर्रुखाबाद",),
    "Fatehpur": ("फतेहपुर",), "Firozabad": ("फिरोजाबाद",), "Gautam Budh Nagar": ("गौतम बुद्ध नगर",),
    "Ghaziabad": ("गाजियाबाद", "गाज़ियाबाद"), "Ghazipur": ("गाजीपुर", "गाज़ीपुर"), "Gonda": ("गोंडा",),
    "Gorakhpur": ("गोरखपुर",), "Hamirpur": ("हमीरपुर",), "Hardoi": ("हरदोई",), "Hathras": ("हाथरस",),
    "Jalaun (Orai)": ("जालौन", "उरई"), "Jaunpur": ("जौनपुर",), "Jhansi": ("झांसी", "झाँसी"),
    "Kannauj": ("कन्नौज",), "Kanpur": ("कानपुर",), "Kanpur Dehat": ("कानपुर देहात",),
    "Kasganj": ("कासगंज",), "Kaushambi": ("कौशाम्बी", "कौशांबी"), "Khiri (Lakhimpur)": ("लखीमपुर खीरी",),
    "Kushinagar": ("कुशीनगर",), "Lakhimpur": ("लखीमपुर",), "Lalitpur": ("ललितपुर",), "Lucknow": ("लखनऊ",),
    "Maharajganj": ("महाराजगंज",), "Mahoba": ("महोबा",), "Mainpuri": ("मैनपुरी",), "Mathura": ("मथुरा",),
    "Mau(Maunathbhanjan)": ("मऊ", "मऊनाथ भंजन"), "Meerut": ("मेरठ",), "Mirzapur": ("मिर्जापुर",),
    "Muzaffarnagar": ("मुजफ्फरनगर",), "Pillibhit": ("पीलीभीत",), "Pratapgarh": ("प्रतापगढ़",),
    "Prayagraj": ("प्रयागराज", "इलाहाबाद"), "Raebarelli": ("रायबरेली",), "Rampur": ("रामपुर",),
    "Saharanpur": ("सहारनपुर",), "Sambhal": ("संभल",), "Sant Kabir Nagar": ("संत कबीर नगर",),
    "Shahjahanpur": ("शाहजहांपुर",), "Shamli": ("शामली",), "Shravasti": ("श्रावस्ती",),
    "Siddharth Nagar": ("सिद्धार्थनगर",), "Sitapur": ("सीतापुर",), "Sonbhadra": ("सोनभद्र",),
    "Unnao": ("उन्नाव",), "Varanasi": ("वाराणसी", "बनारस"),
}

# Standard Hindi cardinals 1–100. Sarvam translate handles longer forms; this
# direct map also covers native-script or Roman-Hindi transcription fallbacks.
HINDI_CARDINALS = (
    "", "एक", "दो", "तीन", "चार", "पांच", "छह", "सात", "आठ", "नौ", "दस", "ग्यारह", "बारह", "तेरह", "चौदह", "पंद्रह", "सोलह", "सत्रह", "अठारह", "उन्नीस", "बीस", "इक्कीस", "बाईस", "तेईस", "चौबीस", "पच्चीस", "छब्बीस", "सत्ताईस", "अट्ठाईस", "उनतीस", "तीस", "इकतीस", "बत्तीस", "तैंतीस", "चौंतीस", "पैंतीस", "छत्तीस", "सैंतीस", "अड़तीस", "उनतालीस", "चालीस", "इकतालीस", "बयालीस", "तैंतालीस", "चवालीस", "पैंतालीस", "छियालीस", "सैंतालीस", "अड़तालीस", "उनचास", "पचास", "इक्यावन", "बावन", "तिरपन", "चौवन", "पचपन", "छप्पन", "सत्तावन", "अट्ठावन", "उनसठ", "साठ", "इकसठ", "बासठ", "तिरसठ", "चौंसठ", "पैंसठ", "छियासठ", "सड़सठ", "अड़सठ", "उनहत्तर", "सत्तर", "इकहत्तर", "बहत्तर", "तिहत्तर", "चौहत्तर", "पचहत्तर", "छिहत्तर", "सतहत्तर", "अठहत्तर", "उन्नासी", "अस्सी", "इक्यासी", "बयासी", "तिरासी", "चौरासी", "पचासी", "छियासी", "सतासी", "अट्ठासी", "नवासी", "नब्बे", "इक्यानवे", "बानवे", "तिरानवे", "चौरानवे", "पंचानवे", "छियानवे", "सत्तानवे", "अट्ठानवे", "निन्यानवे", "सौ",
)
HINDI_NUMBER_ALIASES = {word: number for number, word in enumerate(HINDI_CARDINALS) if word}
ROMAN_HINDI_CARDINALS = (
    "", "ek", "do", "teen", "char", "paanch", "cheh", "saat", "aath", "nau", "das", "gyarah", "barah", "terah", "chaudah", "pandrah", "solah", "satrah", "atharah", "unnis", "bees", "ikkees", "bais", "teis", "chaubees", "pachchees", "chhabbees", "sattais", "atthais", "untees", "tees", "ikatees", "battis", "taintees", "chauntees", "paintees", "chhatees", "saintees", "adtees", "untalis", "chalis", "iktalis", "bayalis", "taintalis", "chawalis", "paintalis", "chhiyalis", "saintalis", "adtalis", "unchaas", "pachaas", "ikyawan", "bawan", "tirpan", "chauwan", "pachpan", "chappan", "sattawan", "athawan", "unsath", "saath", "iksath", "basath", "tirsath", "chaunsath", "painsath", "chhiyasath", "sadsath", "adsath", "unhattar", "sattar", "ikhattar", "bahattar", "tihattar", "chauhattar", "pachhattar", "chihattar", "satahattar", "athhattar", "unasi", "assi", "ikyasi", "bayasi", "tirasi", "chaurasi", "pachasi", "chhiyasi", "satasi", "athasi", "navasi", "nabbe", "ikyanave", "baanave", "tiranave", "chauranave", "panchanave", "chhiyanave", "sattanave", "athanave", "ninyanave", "sau",
)
HINDI_NUMBER_ALIASES.update({word: number for number, word in enumerate(ROMAN_HINDI_CARDINALS) if word})
HINDI_NUMBER_ALIASES.update({
    "पाँच": 5, "छः": 6, "chaar": 4, "panch": 5, "chhah": 6,
    "aath": 8, "nau": 9, "saitees": 37, "saintees": 37,
    "saintees": 37, "aththawan": 58, "anthawan": 58,
})
