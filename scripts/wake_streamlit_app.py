"""Visite l'app Streamlit dans un vrai navigateur, comme le ferait un visiteur, pour qu'elle ne s'endorme pas.

Streamlit Community Cloud met une app en veille après environ 12 h sans visite. Un simple appel HTTP ne compte pas :
il faut un navigateur qui ouvre la page. Ce script (lancé par .github/workflows/keepalive.yml) :
  1. ouvre l'adresse de l'app (variable d'environnement APP_URL) ;
  2. si l'app dort, clique sur le bouton « Yes, get this app back up! » ;
  3. attend que l'app soit réellement chargée, la garde ouverte quelques secondes, et enregistre une capture
     (wake_app.png) pour voir ce qu'il a vu en cas de problème.
Code de sortie 0 si l'app s'affiche, 1 sinon (le workflow échoue alors et GitHub t'envoie un e-mail).
"""
import os
import re
import sys
import time

from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

WAKE_BUTTON = re.compile(r"get this app back up", re.IGNORECASE)
APP_READY = '[data-testid="stApp"]'        # présent dans toute app Streamlit chargée
LOAD_TIMEOUT_S = 150                       # réveiller une app peut prendre une à deux minutes
STAY_OPEN_S = 10                           # on reste connecté un moment, comme un vrai visiteur
SCREENSHOT = "wake_app.png"


def app_is_loaded(page) -> bool:
    """L'app tourne dans une iframe sur *.streamlit.app : on cherche donc dans toutes les frames."""
    return any(frame.locator(APP_READY).count() > 0 for frame in page.frames)


def main() -> int:
    url = os.environ.get("APP_URL", "").strip()
    if not url.startswith("https://"):
        print("APP_URL est vide ou invalide : ajoutez le secret APP_URL (adresse https://... de l'app).")
        return 1

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        loaded = False
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=60_000)
            button = page.get_by_role("button", name=WAKE_BUTTON)
            try:
                button.wait_for(state="visible", timeout=15_000)
            except PlaywrightTimeout:
                print("Pas de bouton de réveil : l'app était déjà éveillée.")
            else:
                print("L'app dormait : clic sur le bouton de réveil.")
                button.click()

            deadline = time.time() + LOAD_TIMEOUT_S
            while time.time() < deadline and not loaded:
                loaded = app_is_loaded(page)
                if not loaded:
                    page.wait_for_timeout(2_000)
            if loaded:
                print(f"App chargée. Visite gardée ouverte {STAY_OPEN_S} s.")
                page.wait_for_timeout(STAY_OPEN_S * 1_000)
            else:
                print(f"L'app ne s'est pas affichée en {LOAD_TIMEOUT_S} s (voir la capture).")
        finally:
            page.screenshot(path=SCREENSHOT)
            browser.close()
    return 0 if loaded else 1


if __name__ == "__main__":
    sys.exit(main())
