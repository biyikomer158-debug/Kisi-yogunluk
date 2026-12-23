"""Halk ve Yoneticiler Icin Alan Yogunluk Paneli: yogunluk.db verisini gosterir.

Gorunum: acik temali (gokyuzu mavisi-beyaz), yuksek kontrastli,
hava durumu uygulamasi sadeliginde (7'den 70'e).

Calistirma:
    streamlit run app.py

Bagimliliklar (requirements.txt):
    streamlit, plotly, pandas
"""

import sqlite3
from datetime import datetime
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

DB_PATH = str(Path(__file__).resolve().with_name("yogunluk.db"))

# Esikler (kisi/m2)
DUSUK_ESIK = 0.5     # Dusuk -> Rahat
YUKSEK_ESIK = 1.0    # Ustu -> Kalabalik
MIN_OLCUM = 3        # Tahmin icin en az olcum sayisi
TAHMIN_SONUM = 0.8   # Tahmin yumusatma katsayisi

AYLAR = {
    1: "Ocak", 2: "Subat", 3: "Mart", 4: "Nisan",
    5: "Mayis", 6: "Haziran", 7: "Temmuz", 8: "Agustos",
    9: "Eylul", 10: "Ekim", 11: "Kasim", 12: "Aralik",
}

GUNLER = {
    0: "Pazartesi", 1: "Sali", 2: "Carsamba", 3: "Persembe",
    4: "Cuma", 5: "Cumartesi", 6: "Pazar",
}

TARIH_FORMAT = "{gun}, %d {ay} %Y • %H:%M"


# --- Veritabani katmani ----------------------------------------------------
def load_data(limit=500):
    """DB'den veri okur; hata olursa bos DataFrame doner."""
    try:
        conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        df = pd.read_sql_query(
            "SELECT * FROM yogunluk ORDER BY id DESC LIMIT ?", conn, params=(limit,)
        )
        conn.close()
        return df
    except Exception as exc:
        st.error(f"Veritabani okuma hatasi: {exc}")
        return pd.DataFrame()


# --- Ortak hesaplama fonksiyonlari -----------------------------------------
def durum_etiketi(yogunluk_m2):
    """Yogunluk (kisi/m2) -> (Etiket, Rozet Sinifi, Ikonsuz/Ikonlu Kisa Aciklama)."""
    if yogunluk_m2 < DUSUK_ESIK:
        return "RAHAT", "rozet-rahat", "🟢", "Ortam sakin, bos yer bulmak kolay."
    if yogunluk_m2 <= YUKSEK_ESIK:
        return "HAREKETLİ", "rozet-hareketli", "🟡", "Ortam hareketleniyor, uygun yer azalabilir."
    return "KALABALIK", "rozet-kalabalik", "🔴", "Icerisi yogun, birazdan gelmek daha rahat olabilir."


def doluluk_ve_etiket(kisi, m2, kapasite):
    """(kisi, m2, kapasite) -> (doluluk %, etiket, rozet_sinifi, ikon, aciklama, yogunluk_m2)."""
    try:
        kisi = max(0.0, float(kisi))
    except Exception:
        kisi = 0.0

    try:
        m2 = float(m2)
        if m2 <= 0:
            m2 = 0.0
    except Exception:
        m2 = 0.0

    try:
        kap = int(kapasite) if kapasite and int(kapasite) > 0 else None
    except Exception:
        kap = None

    yogunluk = (kisi / m2) if m2 > 0 else 0.0
    if kap:
        doluluk = (kisi / kap) * 100.0
    elif m2 > 0:
        doluluk = (kisi / m2) * 100.0
    else:
        doluluk = 0.0

    etiket, rozet_sinif, ikon, aciklama = durum_etiketi(yogunluk)
    return doluluk, etiket, rozet_sinif, ikon, aciklama, yogunluk


def sinirli_tahmin(kisi, kapasite, ust_faktor=2.0, sabit_sayac=10.0):
    """Tahmini 0 ve ust sinir arasina kilitler."""
    try:
        kisi = max(0.0, float(kisi))
    except Exception:
        kisi = 0.0

    if kapasite and int(kapasite) > 0:
        ust = float(int(kapasite))
    else:
        ust = max(kisi * ust_faktor, kisi + sabit_sayac)

    return min(max(kisi, 0.0), ust)


def tahmin_hesapla(df, kapasite, pencere=6, sonumleme=TAHMIN_SONUM):
    """Son penceredeki egime gore kisa vadeli tahmin uretir."""
    if df is None or len(df) < MIN_OLCUM:
        return None, "yetersiz veri", None, 0.0

    try:
        son = df.sort_values("id").tail(pencere).copy()
        son["Zaman"] = pd.to_datetime(son["Zaman"], errors="coerce")
        son = son.dropna(subset=["Zaman"])
        if len(son) < MIN_OLCUM:
            return None, "yetersiz veri", None, 0.0

        ilk = son.iloc[0]
        sonit = son.iloc[-1]
        fark_sn = (sonit["Zaman"] - ilk["Zaman"]).total_seconds()
        if fark_sn <= 0:
            return None, "yetersiz veri", None, 0.0

        kisi_ilk = float(ilk["Anlik_Kisi"])
        kisi_son = float(sonit["Anlik_Kisi"])
        egim = (kisi_son - kisi_ilk) / fark_sn
        return kisi_son, "basarili", egim, kisi_son
    except Exception as exc:
        return None, f"tahmin hesaplama hatasi: {exc}", None, 0.0


# --- Simulasyon ------------------------------------------------------------
def simulasyon_verisi(senaryo, sayi=60, aralik_s=5):
    """Demo icin sahte zaman serisi uretir."""
    import random

    random.seed(42)
    zamanlar = pd.date_range("2026-12-15 08:00:00", periods=sayi, freq=f"{aralik_s}s")
    if senaryo == "Sakin":
        ham = [10] * sayi
    elif senaryo == "Yoğunlaşıyor":
        ham = [10 + int(i / sayi * 12) for i in range(sayi)]
    else:  # Yogunluk azaliyor
        ham = [22 - int(i / sayi * 12) for i in range(sayi)]

    rows = [
        (t.strftime("%Y-%m-%d %H:%M:%S"), k, 0, 0, k / 25.0)
        for t, k in zip(zamanlar, ham)
    ]
    df = pd.DataFrame(
        rows,
        columns=["Zaman", "Anlik_Kisi", "Iceri_Giren", "Disari_Cikan", "Yogunluk_M2"],
    )
    df.insert(0, "id", range(1, len(df) + 1))
    return df


# --- Arayuz Stilleri ------------------------------------------------------
def _ana_tema_css():
    st.markdown(
        """
        <style>
        .stApp {
            background: linear-gradient(180deg, #E3F2FD 0%, #F4F9FF 48%, #FFFFFF 100%);
            color: #0F172A;
            font-family: 'Segoe UI', system-ui, -apple-system, sans-serif;
        }
        .ust-cubuk {
            display: flex;
            justify-content: space-between;
            align-items: center;
            background: #FFFFFF;
            border: 1px solid #BFDBFE;
            border-radius: 18px;
            padding: 14px 20px;
            margin-bottom: 18px;
            box-shadow: 0 4px 14px rgba(15, 23, 42, 0.04);
            flex-wrap: wrap;
            gap: 10px;
        }
        .alan-baslik {
            font-size: 1.45rem;
            font-weight: 800;
            color: #0F172A;
            margin: 0;
        }
        .tarih-alt {
            font-size: 0.95rem;
            color: #334155;
            margin: 2px 0 0 0;
        }
        .mod-etiket {
            background: #EFF6FF;
            color: #1D4ED8;
            border: 1px solid #93C5FD;
            padding: 6px 14px;
            border-radius: 999px;
            font-size: 0.9rem;
            font-weight: 700;
        }
        .ana-kart {
            background: #FFFFFF;
            border: 1.5px solid #BFDBFE;
            border-radius: 24px;
            padding: 26px 24px;
            margin-bottom: 20px;
            box-shadow: 0 10px 24px rgba(15, 23, 42, 0.06);
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 20px;
        }
        .ana-kicker {
            font-size: 0.92rem;
            font-weight: 800;
            letter-spacing: 0.05em;
            text-transform: uppercase;
            color: #2563EB;
            margin-bottom: 4px;
        }
        .ana-sayi {
            font-size: 3.5rem;
            font-weight: 900;
            color: #0F172A;
            line-height: 1.05;
            margin: 0;
        }
        .ana-alt {
            font-size: 1.02rem;
            color: #334155;
            margin-top: 8px;
            font-weight: 600;
        }
        .durum-kutu {
            text-align: center;
            max-width: 240px;
        }
        .rozet {
            display: inline-block;
            padding: 9px 20px;
            border-radius: 999px;
            font-size: 1.1rem;
            font-weight: 800;
            margin-bottom: 8px;
        }
        .rozet-rahat {
            background: #DCFCE7;
            color: #166534;
            border: 2px solid #86EFAC;
        }
        .rozet-hareketli {
            background: #FEF3C7;
            color: #92400E;
            border: 2px solid #FCD34D;
        }
        .rozet-kalabalik {
            background: #FEE2E2;
            color: #991B1B;
            border: 2px solid #FCA5A5;
        }
        .durum-aciklama {
            font-size: 0.98rem;
            color: #1E293B;
            line-height: 1.4;
            margin: 0;
            font-weight: 500;
        }
        .bolum-baslik {
            font-size: 1.05rem;
            font-weight: 800;
            color: #0F172A;
            letter-spacing: 0.03em;
            text-transform: uppercase;
            margin: 14px 0 10px 2px;
        }
        .tahmin-kart {
            background: #FFFFFF;
            border: 1px solid #CBD5E1;
            border-radius: 18px;
            padding: 16px 12px;
            text-align: center;
            box-shadow: 0 4px 12px rgba(15, 23, 42, 0.04);
        }
        .tahmin-zaman {
            font-size: 1rem;
            font-weight: 800;
            color: #0F172A;
            margin-bottom: 6px;
        }
        .tahmin-ikon {
            font-size: 1.6rem;
            margin: 4px 0;
        }
        .tahmin-kisi {
            font-size: 1.3rem;
            font-weight: 900;
            color: #0F172A;
        }
        .tahmin-detay {
            font-size: 0.9rem;
            color: #475569;
            font-weight: 600;
            margin-top: 3px;
        }
        .yorum-kutu {
            background: #EFF6FF;
            border-left: 4px solid #2563EB;
            border-radius: 10px;
            padding: 12px 16px;
            margin-top: 12px;
            font-size: 1rem;
            color: #0F172A;
            font-weight: 600;
        }
        @media (max-width: 640px) {
            .ana-sayi { font-size: 2.7rem; }
            .ana-kart { justify-content: center; text-align: center; }
            .durum-kutu { max-width: 100%; }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _tarih_yazi():
    simdi = datetime.now()
    gun = GUNLER[simdi.weekday()]
    ay = AYLAR[simdi.month]
    return simdi.strftime(TARIH_FORMAT.format(gun=gun, ay=ay))


def main():
    st.set_page_config(
        page_title="Anlık Alan Yoğunluğu",
        page_icon="🌤️",
        layout="centered",
    )
    _ana_tema_css()

    # Kenar cubugu: sade yenileme
    with st.sidebar:
        st.header("Hızlı Kontrol")
        if st.button("Veriyi Yenile", use_container_width=True):
            st.cache_data.clear()
            st.rerun()
        st.caption("Kamera görüntüsü kaydedilmez; yalnızca sayısal sayım verisi gösterilir.")

    # Teknik ayarlar ve tablo en alttaki acilir alanda
    with st.expander("Ayrıntılı Veri ve Ayarlar", expanded=False):
        col_a, col_b = st.columns(2)
        with col_a:
            alan = st.selectbox("Alan", ["Ana Salon", "Oda A", "Oda B", "Oda C"])
            m2 = st.number_input("Alan Büyüklüğü (m²)", min_value=1, value=25, step=1)
            kapasite_girdi = st.number_input(
                "Kapasite (kişi, 0 = sınır yok)", min_value=0, value=0, step=1
            )
            kapasite = int(kapasite_girdi) if kapasite_girdi > 0 else None
        with col_b:
            mod = st.radio("Veri Kaynağı", ["Gerçek Ölçüm", "Demo / Simülasyon"])
            senaryo = "Sakin"
            if mod == "Demo / Simülasyon":
                senaryo = st.selectbox(
                    "Demo Senaryosu", ["Sakin", "Yoğunlaşıyor", "Yoğunluk azalıyor"]
                )

        st.caption(
            "Alan (m²) ve kapasite değerleri ayar amaçlıdır. "
            "Demo modu örnek veri üretir, gerçek ölçüm değildir."
        )
        st.divider()
        st.subheader("Son Kayıtlar (Ham Veri)")
        df_raw = load_data(limit=200)
        if df_raw.empty:
            st.info("Veritabanında henüz kayıt bulunmuyor.")
        else:
            st.dataframe(
                df_raw.sort_values("id", ascending=False).head(50),
                use_container_width=True,
                hide_index=True,
            )

    demo = mod == "Demo / Simülasyon"
    if demo:
        df = simulasyon_verisi(senaryo)
        st.info("Demo / Simülasyon modu açık: Gösterilen veriler test amaçlıdır.")
    else:
        df = load_data()
        if df.empty:
            st.warning("Henüz gerçek ölçüm kaydı yok. Sayım süreci çalışırken veri oluşur.")
            return

    df = df.sort_values("id")
    latest = df.iloc[-1]
    anlik = int(latest["Anlik_Kisi"])

    doluluk, etiket, rozet_sinif, ikon, aciklama, yogunluk = doluluk_ve_etiket(
        anlik, m2, kapasite
    )
    mod_metni = f"Demo: {senaryo}" if demo else "Canlı Veri"

    # 1. Ust Baslik Bandi
    st.markdown(
        f"""
        <div class="ust-cubuk">
            <div>
                <p class="alan-baslik">📍 {alan}</p>
                <p class="tarih-alt">{_tarih_yazi()}</p>
            </div>
            <div class="mod-etiket">{mod_metni}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # 2. Ana Anlik Yogunluk Karti
    st.markdown(
        f"""
        <div class="ana-kart">
            <div>
                <div class="ana-kicker">Anlık Yoğunluk</div>
                <p class="ana-sayi">{anlik} Kişi</p>
                <div class="ana-alt">Yaklaşık %{doluluk:.0f} doluluk · {yogunluk:.2f} kişi/m²</div>
            </div>
            <div class="durum-kutu">
                <div class="rozet {rozet_sinif}">{ikon} {etiket}</div>
                <p class="durum-aciklama">{aciklama}</p>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # 3. Kisa Vadeli Gidisat Kartlari
    st.markdown('<div class="bolum-baslik">Kısa Vadeli Gidişat</div>', unsafe_allow_html=True)
    _, durum, egim, son_kisi = tahmin_hesapla(df, kapasite)

    if len(df) < MIN_OLCUM or durum != "basarili" or egim is None:
        st.caption("Tahmin için henüz yeterli ölçüm kaydı oluşmadı.")
        cols = st.columns(4)
        for col, lbl in zip(cols, ["Şimdi", "+15 Dk", "+30 Dk", "+1 Saat"]):
            with col:
                st.markdown(
                    f"""
                    <div class="tahmin-kart">
                        <div class="tahmin-zaman">{lbl}</div>
                        <div class="tahmin-ikon">⏳</div>
                        <div class="tahmin-kisi">–</div>
                        <div class="tahmin-detay">Veri bekleniyor</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
    else:
        slots = [("Şimdi", 0), ("+15 Dk", 15), ("+30 Dk", 30), ("+1 Saat", 60)]
        cols = st.columns(4)
        for col, (lbl, dakika) in zip(cols, slots):
            t_kisi = int(
                round(sinirli_tahmin(son_kisi + egim * dakika * 60 * TAHMIN_SONUM, kapasite))
            )
            t_doluluk, t_etiket, _, t_ikon, _, _ = doluluk_ve_etiket(t_kisi, m2, kapasite)
            with col:
                st.markdown(
                    f"""
                    <div class="tahmin-kart">
                        <div class="tahmin-zaman">{lbl}</div>
                        <div class="tahmin-ikon">{t_ikon}</div>
                        <div class="tahmin-kisi">~{t_kisi} kişi</div>
                        <div class="tahmin-detay">{t_etiket.title()} · %{t_doluluk:.0f}</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

        if egim > 0.001:
            yorum = "Kısa vadede içerideki kişi sayısının artması bekleniyor."
        elif egim < -0.001:
            yorum = "Kısa vadede ortamın biraz daha sakinleşmesi bekleniyor."
        else:
            yorum = "Kısa vadede yoğunluğun benzer seviyede kalması bekleniyor."

        st.markdown(f'<div class="yorum-kutu">💡 {yorum}</div>', unsafe_allow_html=True)

    # 4. Gunun Hareketi Grafigi
    st.markdown('<div class="bolum-baslik">Günün Hareketi</div>', unsafe_allow_html=True)
    graf = df.tail(300).copy()
    graf["Zaman"] = pd.to_datetime(graf["Zaman"], errors="coerce")
    graf = graf.dropna(subset=["Zaman"])

    if graf.empty:
        st.info("Grafik için geçerli zaman verisi bulunamadı.")
    else:
        fig = px.area(
            graf,
            x="Zaman",
            y="Anlik_Kisi",
            labels={"Anlik_Kisi": "Kişi Sayısı", "Zaman": "Saat"},
            color_discrete_sequence=["#2563EB"],
        )
        fig.update_layout(
            hovermode="x unified",
            margin=dict(l=8, r=8, t=10, b=8),
            plot_bgcolor="rgba(255,255,255,0.6)",
            paper_bgcolor="rgba(0,0,0,0)",
            font=dict(color="#0F172A", size=13),
        )
        fig.update_yaxes(gridcolor="#CBD5E1")
        fig.update_xaxes(showgrid=False)
        st.plotly_chart(fig, use_container_width=True)


if __name__ == "__main__":
    main()
