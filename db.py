"""Supabase veritabani okuma modulu (Streamlit Cloud icin)."""

import pandas as pd
import streamlit as st
from supabase import Client, create_client

TABLE_NAME = "yogunluk"


def _get_client() -> Client | None:
    try:
        url = st.secrets["SUPABASE_URL"]
        key = st.secrets["SUPABASE_KEY"]
        return create_client(url, key)
    except Exception as exc:
        st.error(f"Supabase baglanti bilgisi eksik veya hatali: {exc}")
        return None


def load_data(limit: int = 500) -> pd.DataFrame:
    st.write("Aktif URL:", st.secrets.get("SUPABASE_URL"))
    """Supabase'deki yogunluk tablosundan son kayitlari okur."""
    client = _get_client()
    if client is None:
        return pd.DataFrame()

    try:
        response = (
            client.table(TABLE_NAME)
            .select("*")
            .order("id", desc=True)
            .limit(limit)
            .execute()
        )
        rows = response.data or []
        if not rows:
            return pd.DataFrame(
                columns=["id", "Zaman", "Anlik_Kisi", "Iceri_Giren", "Disari_Cikan", "Yogunluk_M2"]
            )
        return pd.DataFrame(rows)
    except Exception as exc:
        st.error(f"Veritabani okuma hatasi: {exc}")
        return pd.DataFrame()
