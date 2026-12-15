import streamlit as st

from app import ROOT_FOLDER
from app.frontend.components.label_image import image_labeler

st.set_page_config(layout="wide")
st.title("Labelling")


def main():
    image_labeler(str(ROOT_FOLDER / "data" / "example"))


main()