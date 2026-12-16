# TOM TxP — Website Downloader

A website-only media downloader interface. No Telegram bot or bot token is required.

## Run on Termux (Android)
```bash
pkg update -y
pkg install python ffmpeg -y
cd TOM-TxP
python -m pip install --upgrade pip
pip install --upgrade -r requirements.txt
python web_app.py
```
Open `http://127.0.0.1:8080` in your phone browser.

## Run on Linux / hosting
```bash
pip install --upgrade -r requirements.txt
python web_app.py
```
Set `HOST=0.0.0.0` and `PORT` if required by your hosting provider. Docker support is included.

## Settings
- `HOST`: bind address (default `0.0.0.0`)
- `PORT`: port (default `8080`)
- `MAX_ACTIVE_DOWNLOADS`: concurrent downloads (default `2`)
- `MAX_FILE_MB`: maximum output size (default `500`)
- `DOWNLOAD_DIR`: temporary output directory
- `YTDLP_COOKIES`: optional path to a valid cookies file for content that requires an authenticated session

Progress is reported by the downloader while the source is being processed. The browser starts saving the file when the server reports that it is ready (100%). FFmpeg is required for MP3 extraction and some video merges.

Only download content you own or have permission to save. Do not use this service to bypass private-content restrictions. Platform availability and quality depend on the source service. YouTube, Instagram and Facebook may change access rules or require a permitted logged-in session; no downloader can guarantee every public link will work. For public deployment, add HTTPS, authentication, rate limiting and monitoring.


## Premium interface update
The TOM TxP logo is embedded directly into the page (header, footer and favicon), so it remains visible even if a hosting static-file path is misconfigured. The Telegram channel button opens https://t.me/txt406.
