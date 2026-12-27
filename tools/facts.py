"""Tomar verified facts (data/profile_facts.md). Career tools shudhu ei file + resume theke likhbe, nijer theke banabe na."""
import os

from .common import data_path

DEFAULT = """# Verified facts about Shorov Saha
# Edit this file yourself. Career tools (resume edit, cover letter, LinkedIn post) may use ONLY these facts and the
# resume. If something is not here, Jarvis must ask instead of guessing. Keep each line true.

## Links
- GitHub: github.com/Shourav52
- LinkedIn: linkedin.com/in/shourav-saha

## Project: AI-Powered Smart Campus Bike Parking Management System
- Built alone (started as a 5-member university project, SE 331 capstone)
- Full-stack web app: React frontend (Vercel), Node.js + Express backend (Render), MongoDB
- Entry/exit and parking management; a Python vision service reads number plates (ANPR) using a PRE-TRAINED model (he did not train it)
- Live: https://parking-frontend-drab.vercel.app
- Client repo: https://github.com/Shourav52/Parking-Frontend
- Server repo: https://github.com/Shourav52/Bike-parking-backend
- NOT built yet (do not claim): parking rules, student portal, email notifications, analytics/export
- NOT true (do not claim): slot reservation, Google Maps, predictive availability, an admin dashboard

## Project: Blood Donation Application
- MERN stack application, completed as a university assignment
- TODO (Shorov): add the real features, tech and links here before using it on a resume

## Project: Jarvis voice assistant
- Python voice assistant: wake word, Groq Whisper speech-to-text, LLM tool calling, text-to-speech
- Tools: notes/tasks/memory, web search, documents/slides/sheets, file search, job-application helpers
- React + TypeScript + Vite + Tailwind dashboard, FastAPI + WebSocket server, Electron desktop app
- Safety: email sending needs explicit confirmation; replies that claim a file was saved without a tool doing it are blocked
- TODO (Shorov): add eval numbers here only after they are measured
"""


def facts_text(limit=5000):
    path = data_path("profile_facts.md")
    if not os.path.isfile(path):
        with open(path, "w", encoding="utf-8") as f:
            f.write(DEFAULT)
    with open(path, encoding="utf-8") as f:
        return f.read()[:limit]
