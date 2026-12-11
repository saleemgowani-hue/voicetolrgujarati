SN VOICE LR  -  Bolkar Transport LR (Bilty) Bharein
SN Softech Solutions

LAPTOP PAR CHALANE KE STEPS (Windows)
1. Python 3.10+ install karein (python.org) - "Add Python to PATH" zaroor tick karein.
2. Is ZIP ko extract karein.
3. run.bat par double-click karein.
   - Pehli baar internet chahiye (libraries install hongi, 2-5 minute).
   - Notepad khulega: .streamlit\secrets.toml mein GEMINI_API_KEY daalein, save karein.
4. Browser mein http://localhost:8501 khulega.

PHONE SE CHALANE KE LIYE (same WiFi)
- Laptop ka IP dekhein (cmd mein: ipconfig), phir phone Chrome mein  http://LAPTOP-IP:8501
- Dhyan: plain http par phone ka mic block ho sakta hai. Phone mic ke liye
  online (HTTPS) Streamlit Cloud version ya type karne wala box use karein.
- Windows Firewall puchhe to "Allow" karein.

KYA KAM KARTA HAI
- Mic/type -> AI se fields -> edit -> Save LR -> pink LR PDF (original format) -> saved list (CSV).
- Data lr.db file mein laptop par save hota hai. Backup ke liye is file ko copy karein.

INTERNET KAB CHAHIYE
- Setup ke waqt aur voice/AI (Gemini) ke liye. LR form, save, PDF aur list internet ke bina chalte hain,
  par bina internet ke "Form bharein" (AI) kaam nahi karega, form haath se bharna hoga.

STREAMLIT CLOUD PAR LE JANE KE LIYE
- app.py, requirements.txt GitHub par daalein, secrets Streamlit Cloud ke Settings > Secrets mein paste karein.
- Online par SQLite permanent nahi rehta, database Supabase/Postgres par shift karna hoga.

LR KE UPAR KI DETAILS / LOGO
- .streamlit\secrets.toml mein COMPANY_NAME, GSTIN, MOBILES, EMAIL, JURISDICTION badlein - ye PDF mein chhapti hain.
- Logo (Hanuman ji) aur digital signature zip mein pehle se hain: logo.png aur signature.png. Badalna ho to Company Details tab se upload karein.
- PDF ka size A4 landscape se thoda lamba hai; print karte waqt "Fit to page" chunein.

UPDATE KAISE KAREIN
- Purane folder mein sirf app.py aur .streamlit\config.toml badlein.
- lr.db (saved LR + company details), .streamlit\secrets.toml aur logo.png ko mat chhedein.

LR WHITE HAI, logo upar-baayen, digital signature 'Signature of Booking Official' par. Freight type (TBB / To Pay / Paid) Weight ke Actual column ke sabse niche chhapta hai. Digital signature band karna ho to form mein checkbox hata dein.
UPDATE: app.py ke saath logo.png aur signature.png bhi copy karein.

MULTIPLE ITEMS
- Form mein Items ki lines hain (Packages / Packing / Description). "Item jodein" se max 8 lines.
- Voice mein bolein: "2 wooden box copper rod aur 5 bori chawal" to 2 line apne aap ban jaati hain.
- Update: app.py aur signature.png (aur logo.png) copy karein.

MOBILE ORDER: LR par numbers us order mein chhapte hain jis order mein Company Details tab mein likhe hain.

QR CODE: PDF ke neeche QR chhapta hai (LR ki details). "QR (PNG)" button se QR alag image ki tarah download/share kar sakte hain.
UPDATE: app.py, requirements.txt, signature.png copy karein.


QR CODE SE LR KHOLNA
--------------------
LR PDF mein jo QR hai, scan karne par wahi LR (poora format) phone mein khulta hai aur wahan se PDF download bhi hota hai.
Iske liye:
1. App online (Streamlit Cloud) par chal rahi ho aur "Public" ho.
2. Company Details > "App ka online link" mein app ka link daalein (jaise https://xxxx.streamlit.app) ya secrets.toml mein APP_URL.
3. secrets.toml mein QR_SECRET = "koi lamba gupt shabd" rakhein (link nakli banne se bachta hai). Ise baad mein badla to purane QR kaam nahi karenge.
Link khulne par sirf usi LR ki details dikhti hain.
Agar APP_URL khali hai to QR mein LR ka text hi aayega (laptop par offline chalate waqt).
Free Streamlit app kuch der use na ho to so jaati hai - pehli baar scan par 30-60 second lag sakte hain.
Naya package pymupdf requirements.txt mein joda gaya hai (LR ki photo dikhane ke liye).


LR SAVE AUR EDIT
----------------
- PDF download (ya WhatsApp) karte hi LR apne aap save ho jaata hai. "Save LR" button se bhi save kar sakte hain.
- "Saved LR" page par sab LR dikhte hain, upar search box hai. LR chunkar "Edit karein" dabayein, form mein khul jaayega.
  Badlav karke PDF download karein, wahi LR update ho jaata hai aur naya PDF (WhatsApp par bhi) chala jaata hai.
- Online (Streamlit Cloud) par LR surakshit rakhne ke liye SUPABASE_SETUP.txt padhein.


GUJARATI LR (is software mein sirf yahi ek format hai)
-----------------------------------------------------
- LR Ahmedabad Transport Co. (Bhavnagar) ke Gujarati LR jaisa banta hai. English / Jai Bajrang wala format hata diya gaya hai.
- Company Details mein naam, Gujarati naam, address, Transporter ID, bank, નોંધ, copy ke naam,
  LR prefix "AHM - ", Booking office, Booked by, Bilty Chg default badal sakte hain.
- Form mein: LR No, Date, Time, Booking Office, To, Consignor + GSTIN, Consignee + GSTIN, Items, Weight,
  Rate (ભાવ), Freight, Sc / Labour / Bilty / GST Chg, To Pay / Paid / TBB, Godown/Door Delivery, Booked by.
  ટોટલ = Freight + Sc + Labour + Bilty + GST (apne aap).
- 3 copy chahiye to Copy ke naam mein likhein: મોકલનાર કોપી, લેનાર કોપી, ઓફિસ કોપી  (PDF mein 3 page).
- Digital signature: Company Details se upload karein (LR par "વતી" ke upar lagega).
- UPDATE: app.py, requirements.txt aur poora "fonts" folder copy karein (GitHub par bhi).
  Purana logo.png / signature.png (Jai Bajrang ka) delete kar dein.

DIRECT PRINT
------------
- LR form mein "🖨️ Print" button: LR save hota hai aur seedha printer ka dialog khulta hai (computer aur mobile dono).
- Dialog na khule to neeche aaye "🖨️ Print dobara karein" button ko dabayein.
- Kaagaz ki size: Company Details > "Print ka kaagaz" mein  LR  (LR pad 236x113mm) ya  A4  likhein.
- Printer dialog mein: Scale = Fit / Default, Margins = None, Headers and footers = band rakhein.
- QR scan karke khule LR page par bhi Print button hai.

SUMMARY SHEET (ચલણ / truck ki LR list)
-------------------------------------
- Menu > "📋 Summary": LR ki tarikh chunein (aur chahein to ગામ), list mein ✔ hata kar jo LR is truck mein nahi hain unhe nikaalein.
- Upar ડ્રાઈવરનું નામ, ટ્રક નં., સરનામું bharein. Summary No. apne aap agla number leta hai.
- "📄 Summary PDF", "🖨️ Print" (A4 landscape) ya "⬇️ Excel/CSV" - teeno par summary save hoti hai.
- Columns: રસીદ નં. (LR No), વેપારીનું નામ (Consignee), ગામ (To), નંગ, કીલો ગ્રામ, લારી ભાડું (Labour Chg),
  માલની વિગત, ભાડું (LR ka ટોટલ), રીમાર્ક (To Pay / Paid / TBB). Neeche ટોટલ.
- "📂 Purani summary kholein" se pehle bani summary dobara khol kar print kar sakte hain.
