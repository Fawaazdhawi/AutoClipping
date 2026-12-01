# AutoClipping — AI Gaming Auto-Clipper

Aplikasi web lokal untuk memotong video gaming panjang / replay live streaming (Valorant, CS2/CS:GO, Apex Legends, dll.) secara otomatis menjadi klip vertikal **9:16 (1080×1920)** lengkap dengan **Facecam di atas + Gameplay di bawah**, **subtitle word-by-word pop-up ala CapCut/TikTok**, dan encoding cepat **NVIDIA NVENC**.

## Cara Menjalankan

Klik dua kali **`start.bat`** di folder utama proyek ini, atau jalankan secara manual:

```powershell
# Terminal 1 — Backend FastAPI
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# Terminal 2 — Frontend Studio
cd frontend
npm run dev
```

Lalu buka browser di **http://127.0.0.1:5173** (atau **http://127.0.0.1:8000** untuk versi production build).

## Fitur Utama
- **Input Fleksibel:** File video lokal (drag-and-drop atau buka langsung tanpa copy untuk file besar 10–30 GB) & Link YouTube (video panjang / replay live streaming via `yt-dlp`, bisa potong rentang waktu sebelum download).
- **Dual AI Engine:**
  - **AI Lokal (Ollama):** 100% offline & gratis (mendukung model teks & vision seperti `qwen2.5:7b`, `gemma3:4b`, `qwen2.5vl`).
  - **Gemini API (BYOK):** Multimodal (membaca transkrip + sinyal hype + keyframe layar game) via API key kamu sendiri.
- **Deteksi Hybrid Gaming:** Transkrip word-level (`faster-whisper` CUDA), deteksi lonjakan audio (teriakan/ketawa/hype), dan deteksi aktivitas visual/killfeed pojok kanan atas.
- **Visual Split-Screen Editor:** Geser & resize kotak Facecam dan Gameplay langsung di preview video 16:9 dengan live preview 9:16 real-time.
- **Subtitle Word-by-Word Pop-up (.ASS):** Highlight kata aktif ala CapCut/TikTok dengan teks yang bisa diedit sebelum render.
- **Render Super Cepat:** NVIDIA `h264_nvenc` + normalisasi audio `-14 LUFS` (fallback otomatis ke `libx264`).
- **Antigravity MCP Server & Plugin:** Terhubung langsung ke Antigravity lewat [mcp_server.py](backend/mcp_server.py) (16 MCP tools + 3 resources) sehingga kamu bisa memerintahkan agent langsung lewat chat untuk impor video, analisis momen, atur layout/subtitle, hingga render klip otomatis.

## Integrasi MCP (Antigravity & Client MCP Lain)
Plugin Antigravity sudah terpasang otomatis di `C:\Users\Azwin\.gemini\config\plugins\autoclipping\`. Untuk menghubungkan ke client MCP lain, lihat contoh konfigurasi di `mcp_config.example.json`.

