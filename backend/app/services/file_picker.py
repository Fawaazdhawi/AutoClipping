from __future__ import annotations

import sys


def pick_video_file_native() -> str:
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        # Invisible 0x0 topmost owner window to force file dialog to foreground in front of Chrome
        root.overrideredirect(True)
        root.geometry("0x0+0+0")
        root.deiconify()
        root.lift()
        root.focus_force()
        root.attributes("-topmost", True)
        root.after_idle(root.attributes, "-topmost", True)

        try:
            chosen = filedialog.askopenfilename(
                parent=root,
                title="Pilih Video Gaming Lokal (AutoClipping)",
                filetypes=[
                    (
                        "Video Files",
                        "*.mp4 *.mkv *.mov *.webm *.avi *.ts *.MP4 *.MKV *.MOV *.WEBM *.AVI *.TS",
                    ),
                    ("All Files", "*.*"),
                ],
            )
            return chosen or ""
        finally:
            try:
                root.destroy()
            except Exception:
                pass
    except Exception:
        return ""


if __name__ == "__main__":
    path = pick_video_file_native()
    sys.stdout.write(path)
    sys.stdout.flush()
