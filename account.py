"""Page « Mon compte » : connexion, création de compte, déconnexion."""
from __future__ import annotations

import streamlit as st

import auth
import db
import mylist


def sidebar_status() -> None:
    """Petit rappel sous le menu : qui est connecté, ou comment sauvegarder sa liste."""
    session = mylist.user()
    if session:
        st.caption(f"👤 {session['email']}")
    else:
        st.caption("Non connecté : votre liste n'est pas sauvegardée.")


def show_account() -> None:
    st.title("Mon compte")
    url, key = db.credentials()
    if not (url and key):
        st.warning("Les comptes ne sont pas disponibles : la base de données n'est pas configurée.")
        return

    session = mylist.user()
    if session:
        st.success(f"Connecté : {session['email']}")
        st.write("Votre liste est sauvegardée automatiquement et vous la retrouverez à chaque connexion.")
        if st.session_state.get("auth_remember"):
            st.caption("Vous restez connecté sur cet appareil (30 jours). « Se déconnecter » efface cette mémoire.")
        if st.button("Se déconnecter"):
            mylist.log_out()
            st.rerun()
        return

    st.write("Connectez-vous pour sauvegarder votre liste. "
             "Ce que vous avez déjà ajouté pendant cette visite sera conservé.")
    login_tab, signup_tab = st.tabs(["Connexion", "Créer un compte"])

    with login_tab:
        with st.form("login_form"):
            email = st.text_input("E-mail", key="login_email")
            password = st.text_input("Mot de passe", type="password", key="login_password")
            remember = st.checkbox("Rester connecté sur cet appareil", value=True, key="login_remember")
            submitted = st.form_submit_button("Se connecter")
        if submitted:
            try:
                mylist.log_in(auth.sign_in(url, key, email, password), remember=remember)
            except auth.AuthError as exc:
                st.error(str(exc))
            else:
                st.rerun()

    with signup_tab:
        with st.form("signup_form"):
            email = st.text_input("E-mail", key="signup_email")
            password = st.text_input(f"Mot de passe ({auth.MIN_PASSWORD_LENGTH} caractères minimum)",
                                     type="password", key="signup_password")
            remember = st.checkbox("Rester connecté sur cet appareil", value=True, key="signup_remember")
            submitted = st.form_submit_button("Créer mon compte")
        if submitted:
            try:
                session = auth.sign_up(url, key, email, password)
            except auth.AuthError as exc:
                st.error(str(exc))
            else:
                if session:
                    mylist.log_in(session, remember=remember)
                    st.rerun()
                else:
                    st.success("Compte créé ! Un e-mail de confirmation vient de vous être envoyé : "
                               "cliquez sur le lien, puis connectez-vous.")
