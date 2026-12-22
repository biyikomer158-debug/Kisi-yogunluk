"""Yonetici Paneli: yogunluk.db verisini gosterir.

Gorunum: acik temali (gokusek mavisi-beyaz), yuksek kontrastli,
hava durumu uygulamasi sadliginda.

Calistirma:
    streamlit run app.py

Bagimliliklar (requirements.txt):
    streamlit, plotly, pandas
"""

import sqlite3
from datetime import datetime
from pathlib import Path

import db
import pandas as pd
import plotly.express as px
import streamlit as st

DB_PATH = str(Path(__file__).resolve().with_name("yogunluk.db"))

# Eşikler (kişi/m²)
DUSUK_ESIK = 0.5    # Düşük -> Rahat
YUKSEK_ESIK = 1.0   # Üstü -> Kalabalık
MIN_OZETMIK = 3     # Tahmin için en az ölçüm sayısı
TAHMIN_ZARFI = 0.8  # Tahmin yumuşatma (sönümleme) katsayısı

# Türkçe ay isimleri
AYLAR = {
    1: "Ocak", 2: "Şubat", 3: "Mart", 4: "Nisan",
    5: "Mayıs", 6: "Haziran", 7: "Temmuz", 8: "Ağustos",
    9: "Eylül", 10: "Ekim", 11: "Kasım", 12: "Aralık",
}

TARIH_FORMAT = "%d {ay} %Y %H:%M"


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
    """Yoğunluk (kişi/m²) -> (Rahat / Hareketli / Kalabalık, renk)."""
    if yogunluk_m2 < DUSUK_ESIK:
        return "Rahat", "#2e7d32"
    if yogunluk_m2 <= YUKSEK_ESIK:
        return "Hareketli", "#e65100"
    return "Kalabalık", "#c62828"


def doluluk_ve_etiket(kisi, m2, kapasite):
    """(kişi, m², kapasite) -> (doluluk %, etiket, renk, yoğunluk kişi/m²).

    Sıfıra bölme ve eksik m² durumunu ele alır. Kapasite verilmişse
    doluluk = kişi/kapasite; aksi halde kişi/m² bazlı hesaplanır.
    """
    try:
        kisi = float(kisi)
    except Exception:
        kisi = 0.0
    if kisi < 0:
        kisi = 0.0

    try:
        m2 = float(m2)
    except Exception:
        m2 = 0.0
    if m2 <= 0:
        m2 = 0.0

    try:
        kapasite = float(kapasite) if kapasite else 0.0
    except Exception:
        kapasite = 0.0
    if kapasite <= 0:
        kapasite = None

    yogunluk = kisi / m2 if m2 > 0 else 0.0
    if kapasite:
        doluluk = kisi / kapasite * 100.0
    else:
        doluluk = (kisi / m2 * 100.0) if m2 > 0 else 0.0

    etiket, renk = durum_etiketi(yogunluk)
    return doluluk, etiket, renk, yogunluk


def sinirli_tahmin(kisi, kapasite, mevcut_kisi=None, ust_faktor=1.5, sabit_sayac=5.0):
    """Tahmini 0..ust sinir arasina kilitler.

    - Aşırı sıçramaları engeller: alt sinir mevcut_kisi * 0.25 (en az 1),
      üst sinir kapasite veya mevcut_kisi * ust_faktor + sabit_sayac.
    - Kapasite yoksa (0/None) makul bir üst sinir uygulanir.
    """
    kisi = float(kisi) if kisi is not None else 0.0
    if kisi < 0:
        kisi = 0.0

    alt = 1.0
    if mevcut_kisi is not None:
        try:
            mevcut = float(mevcut_kisi)
        except Exception:
            mevcut = 0.0
        if mevcut > 0:
            alt = max(1.0, mevcut * 0.25)

    if kapasite and float(kapasite) > 0:
        ust = float(kapasite)
    else:
        ust = max(kisi * ust_faktor + sabit_sayac, 40.0)

    return min(max(kisi, alt), ust)


def tahmin_hesapla(df, kapasite, mevcut_kisi=None, pencere=6, sonumleme=TAHMIN_ZARFI):
    """Tahmin döndürür.

    Yöntem: son pencereye dogrusal regresyon (en kucuk kareler) ile
    dakika basina kisi degisimi (egim) hesaplanir. Eğim makr bir araliga
    (+/-0.4 kisi/dk) kirpilir, uzak vadeye dogru kademeli sönüm uygulanir.
    Sonuç 0..ust sinir ile sınırlanır.
    Döner: (tahmin15_kisi | None, durum_metni, egim_dk, son_kisi)
    """
    if df is None or len(df) < MIN_OZETMIK:
        return None, "yetersiz veri", None, 0.0

    try:
        son = df.sort_values("id").tail(pencere).copy()
        son["Zaman"] = pd.to_datetime(son["Zaman"], errors="coerce")
        son = son.dropna(subset=["Zaman"])
        if len(son) < MIN_OZETMIK:
            return None, "yetersiz veri", None, 0.0

        times = son["Zaman"].astype("int64") / 1_000_000_000.0  # saniye
        ys = son["Anlik_Kisi"].astype(float)
        n = len(times)
        t_mean = float(times.mean())
        y_mean = float(ys.mean())
        num = float(((times - t_mean) * (ys - y_mean)).sum())
        den = float(((times - t_mean) ** 2).sum())
        egim_sn = num / den if den > 0 else 0.0  # kisi/saniye

        # Eğim: kisi/dakika, makr araliga kirp (+/-0.2 kisi/dk)
        egim_dk = egim_sn * 60.0
        egim_dk = max(-0.2, min(0.2, egim_dk))

        kisi_son = float(ys.iloc[-1])

        def tahmin_dk(dakika, dampen=1.0):
            tahmin = kisi_son + egim_dk * dakika * sonumleme * dampen
            return sinirli_tahmin(tahmin, kapasite, mevcut_kisi=kisi_son)

        return tahmin_dk(15), "basarili", egim_dk, kisi_son
    except Exception as exc:
        return None, f"tahmin hesaplama hatasi: {exc}", None, 0.0


# --- Simulasyon ------------------------------------------------------------
def simulasyon_verisi(senaryo, sayi=60, aralik_s=5):
    """Demo icin sahte zaman serisi uretir (gercek olmaz).

    Surekli tam sayi degerler uretilir; son 6 olculumde yon açıkça görünür.
    Sakin: 9-11 bandinda hafif dalgalanma. Yogunlasiyor: 10'dan kademeli artis.
    Yogunluk azaliyor: 18'dan ~10'a dogru kademeli dusus, sifira yaklasmaz.
    """
    import random

    random.seed(42)
    zamanlar = pd.date_range("2026-12-15 08:00:00", periods=sayi, freq=f"{aralik_s}s")

    if senaryo == "Sakin":
        # 9-11 bandinda, cok fazla 10, yatay yön. Son 6 nokta sabit 10,
        # bu sayi tahmin ve yorum metni entre sakin kalir.
        ham = []
        for i in range(sayi):
            if i >= sayi - 6:
                ham.append(10)
            else:
                ham.append(max(9, min(11, 10 + random.choice([-1, 0, 0, 0, 0, 0, 1]))))
    elif senaryo == "Yoğunlaşıyor":
        # 10'dan baslayarak ~20'ye dogru kademeli, belirgin artis
        ham = [max(9, min(20, round(10 + (i / sayi) * 10 + random.uniform(-0.6, 0.6)))) for i in range(sayi)]
    else:  # Yoğunluk azaliyor - kademeli dusus, asgari 10, sifira yaklasmaz
        ham = [max(10, min(18, round(18 - (i / sayi) * 8 + random.uniform(-0.6, 0.6)))) for i in range(sayi)]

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


# --- Arayuz ----------------------------------------------------------------
def _ana_tema_css():
    st.markdown(
        """
        <style>
        .ust-band {
            background:#e3f2fd;
            border:1px solid #90caf9;
            border-radius:14px;
            padding:16px 20px;
            margin-bottom:16px;
        }
        .ust-band h1 {
            margin:0; color:#0d47a1; font-size:26px;
        }
        .ust-band p {
            margin:4px 0 0 0; color:#1565c0; font-size:14px;
        }
        .buyuk-kart {
            background:#f5f9ff;
            border:2px solid #1e88e5;
            border-radius:18px;
            padding:26px 20px;
            text-align:center;
            margin-bottom:18px;
        }
        .buyuk-kart .baslik {
            color:#1e88e5; font-size:16px; font-weight:bold; letter-spacing:1px;
        }
        .buyuk-kart .deger {
            color:#0d47a1; font-size:56px; font-weight:bold; line-height:1;
        }
        .buyuk-kart .doluluk {
            color:#1565c0; font-size:18px; margin-top:6px;
        }
        .rozet {
            display:inline-block; padding:6px 16px; border-radius:20px;
            color:#fff; font-weight:bold; font-size:15px; margin-top:10px;
        }
        .tahmin-kart {
            background:#ffffff;
            border:1px solid #cfd8dc;
            border-radius:14px;
            padding:16px 10px;
            text-align:center;
            height:100%;
        }
        .tahmin-kart .etiket {
            color:#546e7a; font-size:13px; font-weight:bold;
        }
        .tahmin-kart .deger {
            color:#0d47a1; font-size:30px; font-weight:bold;
        }
        .tahmin-kart .doluluk {
            color:#1565c0; font-size:13px; margin-top:4px;
        }
        .grafik-baslik {
            color:#0d47a1; font-size:16px; font-weight:bold;
            margin-top:10px; margin-bottom:6px;
        }
        .ayrac { border:0; height:1px; background:#cfd8dc; margin:16px 0; }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _tarih_yazi():
    simdi = datetime.now()
    ay = AYLAR[simdi.month]
    return simdi.strftime(TARIH_FORMAT.format(ay=ay))


def _rozet_html(etiket, renk):
    return (
        f"<span class='rozet' style='background:{renk};'>{etiket}</span>"
    )


def main():
    st.set_page_config(page_title="Insan Sayaci Yonetici Paneli", layout="wide")
    _ana_tema_css()
    st.title("Insan Sayaci - Yonetici Paneli")

    # Veritabani tablosunu baslangicta garanti altina al
    try:
        db.init_db(path=DB_PATH)
    except Exception as exc:
        st.error(f"Veritabani baslatma hatasi: {exc}")

    # Kenar çubuğu: sadece yenileme
    with st.sidebar:
        st.header("Ayarlar")
        if st.button("Yenile"):
            st.cache_data.clear()
        st.caption("Veri yogunluk.db'den okunur.")

    # Teknik ayarlar en altaki expander'da
    with st.expander("Ayrıntılı Veri ve Ayarlar", expanded=False):
        colA, colB = st.columns(2)
        with colA:
            alan = st.selectbox("Alan", ["Ana Salon", "Oda A", "Oda B", "Oda C"])
            m2 = st.number_input("Alan (m²)", min_value=1.0, value=25.0, step=1.0)
            kapasite = st.number_input(
                "Kapasite (kişi, 0 = sınır yok)", min_value=0, value=0, step=1
            )
            kapasite = int(kapasite) if kapasite and kapasite > 0 else None
        with colB:
            st.subheader("Görünüm")
            mod = st.radio("Veri modu", ["Gerçek Ölçüm", "Demo / Simülasyon"])
            senaryo = "Sakin"
            if mod.startswith("Demo"):
                senaryo = st.selectbox(
                    "Senaryo", ["Sakin", "Yoğunlaşıyor", "Yoğunluk azalıyor"]
                )
        st.caption(
            "m² kamerayla ölçülmez; buradaki değer ayar olarak geçerlidir. "
            "Demo verisi gerçek ölçüm değildir."
        )
        st.divider()
        st.subheader("Ham Veri Tablosu")
        df_raw = load_data(limit=200)
        if df_raw.empty:
            st.info("Henüz kayıt yok.")
        else:
            st.dataframe(
                df_raw.sort_values("id", ascending=False).head(50),
                use_container_width=True,
            )

    # Veri seçimi
    demo = mod.startswith("Demo")
    if demo:
        df = simulasyon_verisi(senaryo)
        st.info("Demo / Simülasyon: Bu ekranda gösterilen veriler örnektir, gerçek ölçüm değildir.")
    else:
        df = load_data()
        if df.empty:
            st.warning("Henüz gerçek ölçüm kaydı yok. Sayım süreci çalışırken veri oluşur.")
            return

    df = df.sort_values("id")
    st.caption(f"Alan: {alan}  |  Durum: {'Demo / Simülasyon' if demo else 'Gerçek Ölçüm'}")

    latest = df.iloc[-1]
    anlik = int(latest["Anlik_Kisi"])
    doluluk, etiket, renk, yogunluk = doluluk_ve_etiket(anlik, m2, kapasite)

    # Üst band: alan adı ve tarih
    st.markdown(
        f"<div class='ust-band'>"
        f"<h1>{alan}</h1>"
        f"<p>{_tarih_yazi()}</p>"
        f"</div>",
        unsafe_allow_html=True,
    )

    # 1. Büyük "Anlık Yoğunluk" kartı
    st.markdown("<div class='buyuk-kart'>", unsafe_allow_html=True)
    st.markdown(f"<div class='baslik'>Anlık Yoğunluk</div>", unsafe_allow_html=True)
    st.markdown(f"<div class='deger'>{anlik} kişi</div>", unsafe_allow_html=True)
    st.markdown(
        f"<div class='doluluk'>Doluluk: {doluluk:.1f}%  ·  Yoğunluk: {yogunluk:.2f} kişi/m²</div>",
        unsafe_allow_html=True,
    )
    st.markdown(_rozet_html(etiket, renk), unsafe_allow_html=True)
    st.markdown("</div>", unsafe_allow_html=True)

    # Ayrac
    st.markdown("<hr class='ayrac'>", unsafe_allow_html=True)

    # 2. Tahmin kartları (yan yana 4)
    st.markdown("<div class='grafik-baslik'>Kısa Vadeli Tahmin</div>", unsafe_allow_html=True)
    if len(df) < MIN_OZETMIK:
        st.warning("Tahmin için en az 3 ölçüm gerekiyor (yetersiz veri).")
        cols = st.columns(4)
        for kolon, lbl in zip(cols, ["Şimdi", "+15 Dk", "+30 Dk", "+1 Saat"]):
            with kolon:
                st.markdown("<div class='tahmin-kart'>", unsafe_allow_html=True)
                st.markdown(f"<div class='etiket'>{lbl}</div>", unsafe_allow_html=True)
                st.markdown("<div class='deger'>–</div>", unsafe_allow_html=True)
                st.markdown("<div class='doluluk'>yetersiz veri</div>", unsafe_allow_html=True)
                st.markdown("</div>", unsafe_allow_html=True)
    else:
        _, durum, eğim, son_kisi = tahmin_hesapla(df, kapasite)
        if durum != "basarili" or eğim is None:
            st.warning(f"Tahmin üretilemedi: {durum}")
        else:
            # Uzak vadeye dogru kademeli sönüm faktörleri (15 dk = tam etki)
            dampen_icin = {0: 1.0, 15: 1.0, 30: 0.70, 60: 0.50}

            def tahmin_dk(dakika):
                dampen = dampen_icin.get(dakika, 0.50)
                tahmin = son_kisi + eğim * dakika * TAHMIN_ZARFI * dampen
                return sinirli_tahmin(tahmin, kapasite, mevcut_kisi=son_kisi)

            slots = [("Şimdi", 0), ("+15 Dk", 15), ("+30 Dk", 30), ("+1 Saat", 60)]
            kolonlar = st.columns(4)
            for (lbl, dakika), kolon in zip(slots, kolonlar):
                with kolon:
                    t_kisi = tahmin_dk(dakika)
                    t_doluluk, _, t_renk, t_yogunluk = doluluk_ve_etiket(
                        t_kisi, m2, kapasite
                    )
                    st.markdown("<div class='tahmin-kart'>", unsafe_allow_html=True)
                    st.markdown(f"<div class='etiket'>{lbl}</div>", unsafe_allow_html=True)
                    st.markdown(f"<div class='deger'>{int(round(t_kisi))} kişi</div>", unsafe_allow_html=True)
                    st.markdown(
                        f"<div class='doluluk'>Doluluk: {t_doluluk:.1f}%</div>",
                        unsafe_allow_html=True,
                    )
                    st.markdown(_rozet_html(durum_etiketi(t_yogunluk)[0], t_renk), unsafe_allow_html=True)
                    st.markdown("</div>", unsafe_allow_html=True)

            if eğim > 0.001:
                yorum = "Önümüzdeki 30 dakikada yoğunluğun artması bekleniyor."
            elif eğim < -0.001:
                yorum = "Önümüzdeki 30 dakikada yoğunluğun azalması bekleniyor."
            else:
                yorum = "Yoğunluk neredeyse sabit görünüyor."
            st.markdown(f"**Yorum:** {yorum}")

    # Ayrac
    st.markdown("<hr class='ayrac'>", unsafe_allow_html=True)

    # 3. "Günün Hareketi" alan grafiği
    st.markdown("<div class='grafik-baslik'>Günün Hareketi</div>", unsafe_allow_html=True)
    graf = df.sort_values("id").tail(300).copy()
    graf["Zaman"] = pd.to_datetime(graf["Zaman"], errors="coerce")
    graf = graf.dropna(subset=["Zaman"])
    if graf.empty:
        st.info("Grafik için geçerli zaman verisi yok.")
    else:
        fig = px.area(
            graf,
            x="Zaman",
            y="Anlik_Kisi",
            title=None,
            labels={"Anlik_Kisi": "Kişi", "Zaman": "Zaman"},
            color_discrete_sequence=["#1e88e5"],
        )
        fig.update_layout(
            hovermode="x unified",
            margin=dict(l=10, r=10, t=10, b=10),
            plot_bgcolor="rgba(0,0,0,0)",
            paper_bgcolor="rgba(0,0,0,0)",
        )
        fig.update_yaxes(gridcolor="#e0e0e0")
        fig.update_xaxes(showgrid=False)
        st.plotly_chart(fig, use_container_width=True)


if __name__ == "__main__":
    main()
