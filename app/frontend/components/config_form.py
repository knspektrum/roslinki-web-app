from collections.abc import Callable

import requests
import streamlit as st

from app.logic import get_shared
from app.logic.chamber.chamber import Field
from app.frontend.utils import get_logger


@st.dialog("🔄 Potwierdzenie restartu")
def confirm_reboot_dialog(chamber_name: str, config):
    st.warning(
        f"Czy na pewno chcesz zrestartować **{chamber_name}** (`{config.raspberry.url}`)?\n\n"
        "Malina uruchomi się ponownie – komora będzie niedostępna przez ok. 30–45 sekund."
    )
    d_col1, d_col2 = st.columns(2)
    with d_col1:
        if st.button("Anuluj", key=f"cancel_reboot_{chamber_name}", width="stretch"):
            st.rerun()
    with d_col2:
        if st.button("⚠️ Tak, restartuj", key=f"confirm_reboot_{chamber_name}", width="stretch"):
            if config.reboot_chamber():
                st.toast(f"🔄 Wysłano polecenie restartu do {chamber_name}!")
            else:
                st.toast(
                    f"❌ Nie udało się zrestartować {chamber_name} "
                    "(sprawdź połączenie z RPi oraz endpoint /reboot)."
                )
            st.rerun()


def callback_generator(chamber: str, reader: list[Field]) -> Callable:
    logger = get_logger(chamber)
    config = get_shared()[chamber]

    def callback():
        form_values = {
            field.name: st.session_state[f"{chamber}-{field.name}"] for field in reader
        }
        rpi_address = st.session_state[f"{chamber}-rpi-address"]
        
        with config:
            config.set(**form_values)
            config.raspberry.url = rpi_address
            config.save()
            
        logger.info(
            "Parameters has been changed to:\n\t"
            + "\n\t".join(
                f"{field.fullname}: {form_values[field.name]}" for field in reader
            )
        )

    return callback


def config_form(chamber: str):
    config = get_shared()[chamber]
    
    with st.form(f"{chamber}-settings"):
        with config:
            reader = config.reader()
            
            rpi_address = config.raspberry.url

        n = (len(reader) + 1) // 2
        cols = st.columns([1, 1])
        with cols[0]:
            for field in reader[:n]:
                st.number_input(
                    field.fullname,
                    value=field.value,
                    placeholder="Type a number...",
                    key=f"{chamber}-{field.name}",
                )
            st.text_input(
                "Raspberry PI address",
                value=rpi_address,
                placeholder="10.28.146.80:5003",
                key=f"{chamber}-rpi-address",
            )
        with cols[1]:
            for field in reader[n:]:
                st.number_input(
                    field.fullname,
                    value=field.value,
                    placeholder="Type a number...",
                    key=f"{chamber}-{field.name}",
                )
            
        submitted = st.form_submit_button(
            "Save", on_click=callback_generator(chamber, reader)
        )
        
        if submitted:
            st.success("Settings saved and sent to device successfully!", icon="✅")

    st.divider()
    if st.button(
        f"🔄 Reboot {chamber}",
        key=f"btn_reboot_{chamber}",
        width="stretch",
    ):
        confirm_reboot_dialog(chamber, config)