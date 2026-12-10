# 🚀 AWS Lightsail ($3.50/Month) 24/7 Deployment Guide

यह गाइड आपको सिखाती है कि कैसे अपने **PrahaarTube LMS** को AWS Lightsail पर 24/7 लाइव करना है, ताकि:
1. **आपका लैपटॉप बंद होने के बाद भी** वेबसाइट हमेशा चलती रहे।
2. आप और आपके दोस्त किसी भी फोन, टैबलेट या लैपटॉप से बिना किसी रुकावट के पढ़ सकें।
3. Telegram से ओरिजिनल चैनल डिलीट होने पर भी आपका डेटा आपके प्राइवेट चैनल `Sweet Suman 1.0` में हमेशा सेफ रहे।

---

## 📋 Prerequisites (ज़रूरी चीजें)
1. एक AWS Account (Amazon Web Services).
2. Lightsail का **\$3.50/month (या \$5/month)** वाला प्लान (पहला 1 महीना Free मिलता है!).

---

## 🛠️ Step-by-Step Deployment Instructions

### Step 1: Create an AWS Lightsail Instance
1. [AWS Lightsail Console](https://lightsail.aws.amazon.com/) पर जाएं और लॉगिन करें।
2. **"Create instance"** बटन पर क्लिक करें।
3. **Platform**: `Linux/Unix` सेलेक्ट करें।
4. **Blueprint**: `OS Only` -> **Ubuntu 24.04 LTS** सेलेक्ट करें।
5. **Instance plan**: **\$3.50 USD/month** (512 MB RAM, 1 vCPU, 20 GB SSD, 1 TB Data Transfer) या **\$5.00/month** (1 GB RAM - Recommended for heavy streaming).
6. **Identify your instance**: नाम रखें (जैसे `prahaar-tube-lms`).
7. **"Create instance"** पर क्लिक करें। 1-2 मिनट में instance **Running** हो जाएगा।

---

### Step 2: Open Firewall Ports in Lightsail
1. अपनी instance पर क्लिक करें -> **Networking** टैब में जाएं।
2. **IPv4 Firewall** में:
   - **Add rule** -> `HTTP` (Port 80) जोड़ें।
   - **Add rule** -> `HTTPS` (Port 443) जोड़ें।
3. **Attach static IP**:
   - उसी Networking टैब में "Attach static IP" पर क्लिक करें और इसे नाम देकर अटैच कर दें (यह 100% Free रहता है जब तक instance एक्टिव है).

---

### Step 3: Upload Project Files to Lightsail
आप अपने लैपटॉप से PowerShell या WinSCP / FileZilla के जरिए फाइल्स भेज सकते हैं:

1. **Option A (PowerShell SCP - सबसे आसान)**:
   अपने लैपटॉप में PowerShell खोलें:
   ```powershell
   scp -i "C:\path\to\YourLightsailKey.pem" -r "C:\Users\hp\.gemini\antigravity\scratch\telegram_course_downloader" ubuntu@YOUR_STATIC_IP:/home/ubuntu/
   ```

2. **महत्वपूर्ण**: `sessions/` फोल्डर में `telegram_downloader_user.session` फाइल को जरूर अपलोड करें, ताकि सर्वर पर दोबारा OTP डालने की जरूरत न पड़े!

---

### Step 4: Run 1-Click Launch on Lightsail
1. Lightsail Console में instance के पास बने **">_ (Connect using SSH)"** बटन पर क्लिक करें।
2. टर्मिनल में यह 2 कमांड चलाएं:
   ```bash
   cd /home/ubuntu/telegram_course_downloader/deploy_lightsail
   chmod +x setup_lightsail.sh
   ./setup_lightsail.sh
   ```

3. Docker अपने आप इंस्टॉल होगा, कंटेनर रन होगा, और आपका पोर्टल हमेशा के लिए **Port 80** पर लाइव हो जाएगा!

---

## 🌐 How to Access Your Portal
- अपने ब्राउज़र में सीधा अपना **Lightsail Static IP** खोलें:
  ```text
  http://YOUR_STATIC_IP
  ```
- अगर आपके पास अपना डोमेन है (जैसे `myclasses.com`), तो DNS में `A Record` बनाकर Lightsail IP डाल दें।
