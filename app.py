import os
import io
import csv
import calendar
from datetime import date, datetime
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, flash, session, Response
from werkzeug.utils import secure_filename
import mysql.connector
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "save_us_secret_key_2026")
UPLOAD_FOLDER = os.path.join("static", "uploads", "struk")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

NAMA_BULAN = [
    (1, "Januari"), (2, "Februari"), (3, "Maret"), (4, "April"),
    (5, "Mei"), (6, "Juni"), (7, "Juli"), (8, "Agustus"),
    (9, "September"), (10, "Oktober"), (11, "November"), (12, "Desember")
]

def get_db_connection():
    return mysql.connector.connect(
        host=os.getenv("DB_HOST", "localhost"),
        user=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASSWORD", ""),
        database=os.getenv("DB_NAME", "save_us")
    )

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "id_user" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated

def hitung_ringkasan_anggaran(cursor, id_user, bulan, tahun, hari_ini):
    cursor.execute("""
        SELECT id_anggaran, total_anggaran, pengeluaran_tetap
        FROM anggaran_bulanan
        WHERE id_user = %s AND bulan = %s AND tahun = %s
    """, (id_user, bulan, tahun))
    anggaran = cursor.fetchone()

    cursor.execute("""
        SELECT COALESCE(SUM(nominal), 0) AS total_sebelum
        FROM transaksi
        WHERE id_user = %s AND MONTH(tanggal) = %s AND YEAR(tanggal) = %s AND tanggal < %s
    """, (id_user, bulan, tahun, hari_ini))
    total_sebelum = float(cursor.fetchone()["total_sebelum"])

    cursor.execute("""
        SELECT COALESCE(SUM(nominal), 0) AS total_hari_ini
        FROM transaksi
        WHERE id_user = %s AND tanggal = %s
    """, (id_user, hari_ini))
    total_hari_ini = float(cursor.fetchone()["total_hari_ini"])

    jumlah_hari = calendar.monthrange(tahun, bulan)[1]
    sisa_hari = max(1, jumlah_hari - hari_ini.day + 1)

    if anggaran:
        total_anggaran = float(anggaran["total_anggaran"])
        pengeluaran_tetap = float(anggaran["pengeluaran_tetap"])
        anggaran_efektif = total_anggaran - pengeluaran_tetap
        sisa_anggaran = max(0, anggaran_efektif - total_sebelum)
        limit_harian = max(0, sisa_anggaran / sisa_hari)
        sisa_limit_hari_ini = max(0, limit_harian - total_hari_ini)
        persen_harian = min(100, round((total_hari_ini / limit_harian) * 100)) if limit_harian > 0 else 100

        if anggaran_efektif <= 0 or (limit_harian > 0 and total_hari_ini > limit_harian):
            status_warna = "Terlampaui"
            status_class = "status-terlampaui"
        elif limit_harian > 0 and (total_hari_ini / limit_harian) >= 0.7:
            status_warna = "Waspada"
            status_class = "status-waspada"
        else:
            status_warna = "Aman"
            status_class = "status-aman"
    else:
        anggaran = None
        total_anggaran = 0
        pengeluaran_tetap = 0
        anggaran_efektif = 0
        sisa_anggaran = 0
        limit_harian = 0
        sisa_limit_hari_ini = 0
        persen_harian = 0
        status_warna = "Belum Diatur"
        status_class = "status-waspada"

    return {
        "anggaran": anggaran,
        "total_anggaran": total_anggaran,
        "pengeluaran_tetap": pengeluaran_tetap,
        "anggaran_efektif": anggaran_efektif,
        "sisa_anggaran": sisa_anggaran,
        "total_sebelum": total_sebelum,
        "total_hari_ini": total_hari_ini,
        "total_terpakai_semua": pengeluaran_tetap + total_sebelum + total_hari_ini,
        "sisa_hari": sisa_hari,
        "limit_harian": limit_harian,
        "sisa_limit_hari_ini": sisa_limit_hari_ini,
        "persen_harian": persen_harian,
        "status_warna": status_warna,
        "status_class": status_class
    }

# --- HALAMAN 1: MASUK & DAFTAR ---
@app.route("/login", methods=["GET", "POST"])
def login():
    if "id_user" in session:
        return redirect(url_for("beranda"))
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM users WHERE email = %s AND password_hash = %s", (email, password))
        user = cursor.fetchone()
        cursor.close()
        conn.close()
        if user:
            session["id_user"] = user["id_user"]
            session["user_nama"] = user["nama"]
            return redirect(url_for("beranda"))
        flash("Email atau kata sandi salah.", "error")
    return render_template("login.html")

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        nama = request.form.get("nama", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        try:
            conn = get_db_connection()
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO users (nama, email, password_hash, tgl_daftar) VALUES (%s, %s, %s, %s)",
                (nama, email, password[:15], date.today())
            )
            conn.commit()
            new_id = cursor.lastrowid
            cursor.close()
            conn.close()
            session["id_user"] = new_id
            session["user_nama"] = nama
            flash("Akun berhasil dibuat! Selamat datang di SAVE-US.", "success")
            return redirect(url_for("beranda"))
        except mysql.connector.Error:
            flash("Email sudah terdaftar atau tidak valid.", "error")
    return render_template("register.html")

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

# --- HALAMAN 2: BERANDA ---
@app.route("/")
@login_required
def beranda():
    id_user = session["id_user"]
    hari_ini = date.today()
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    ringkasan = hitung_ringkasan_anggaran(cursor, id_user, hari_ini.month, hari_ini.year, hari_ini)

    cursor.execute("""
        SELECT t.*, k.nama_kategori, s.teks_ocr
        FROM transaksi t
        JOIN kategori k ON t.id_kategori = k.id_kategori
        LEFT JOIN struk s ON t.id_transaksi = s.id_transaksi
        WHERE t.id_user = %s
        ORDER BY t.waktu_catat DESC
        LIMIT 10
    """, (id_user,))
    transaksi_list = cursor.fetchall()

    cursor.close()
    conn.close()

    return render_template(
        "beranda.html",
        active_page="beranda",
        user_nama=session.get("user_nama", "Mahasiswa"),
        tanggal_teks=hari_ini.strftime("%d %B %Y"),
        transaksi_list=transaksi_list,
        **ringkasan
    )

# --- HALAMAN 3: CATAT PENGELUARAN (INPUT MANUAL & SCAN STRUK) ---
@app.route("/catat", methods=["GET", "POST"])
@login_required
def catat():
    id_user = session["id_user"]
    hari_ini = date.today()
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    if request.method == "POST":
        try:
            nominal = float(request.form.get("nominal", 0))
            id_kategori = int(request.form.get("id_kategori"))
            metode = request.form.get("metode")
            sumber_input = request.form.get("sumber_input", "manual")
            nama_toko = request.form.get("nama_toko") or None
            tanggal = request.form.get("tanggal") or hari_ini.isoformat()
            catatan = request.form.get("catatan") or None

            cursor.execute("""
                INSERT INTO transaksi
                (id_user, id_kategori, nominal, metode, sumber_input, nama_toko, tanggal, waktu_catat, catatan)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (id_user, id_kategori, nominal, metode, sumber_input, nama_toko, tanggal, datetime.now(), catatan))
            id_transaksi = cursor.lastrowid

            if sumber_input == "scan_struk":
                foto = request.files.get("foto_struk")
                teks_ocr = request.form.get("teks_ocr") or f"{nama_toko or 'STRUK'} - RP {int(nominal)}"
                if foto and foto.filename:
                    fname = secure_filename(f"{datetime.now().strftime('%Y%m%d%H%M%S')}_{foto.filename}")
                    save_path = os.path.join(UPLOAD_FOLDER, fname)
                    foto.save(save_path)
                    db_path = f"uploads/struk/{fname}"
                else:
                    db_path = "uploads/struk/default_struk.jpg"

                cursor.execute(
                    "INSERT INTO struk (id_transaksi, path_foto, teks_ocr) VALUES (%s, %s, %s)",
                    (id_transaksi, db_path, teks_ocr)
                )

            conn.commit()
            cursor.close()
            conn.close()
            flash("Pengeluaran berhasil dicatat dan limit harian diperbarui!", "success")
            return redirect(url_for("beranda"))
        except Exception as e:
            conn.rollback()
            flash(f"Gagal menyimpan transaksi: {e}", "error")

    cursor.execute("SELECT * FROM kategori ORDER BY id_kategori ASC")
    kategori_list = cursor.fetchall()
    cursor.close()
    conn.close()

    return render_template(
        "catat.html",
        active_page="catat",
        active_tab=request.args.get("tab", "manual"),
        user_nama=session.get("user_nama", "Mahasiswa"),
        kategori_list=kategori_list,
        hari_ini=hari_ini.isoformat()
    )

@app.route("/transaksi/hapus/<int:id_transaksi>", methods=["POST"])
@login_required
def hapus_transaksi(id_transaksi):
    id_user = session["id_user"]
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM transaksi WHERE id_transaksi = %s AND id_user = %s", (id_transaksi, id_user))
    conn.commit()
    cursor.close()
    conn.close()
    flash("Transaksi berhasil dihapus.", "success")
    return redirect(url_for("beranda"))

# --- HALAMAN 4: KONTROL ANGGARAN ---
@app.route("/anggaran")
@login_required
def anggaran():
    id_user = session["id_user"]
    hari_ini = date.today()
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    ringkasan = hitung_ringkasan_anggaran(cursor, id_user, hari_ini.month, hari_ini.year, hari_ini)
    progress_kategori = []

    if ringkasan["anggaran"]:
        id_anggaran = ringkasan["anggaran"]["id_anggaran"]
        cursor.execute("""
            SELECT ak.id_anggaran_kategori, k.nama_kategori, ak.batas_nominal,
                   COALESCE(SUM(t.nominal), 0) AS terpakai
            FROM anggaran_kategori ak
            JOIN kategori k ON ak.id_kategori = k.id_kategori
            LEFT JOIN transaksi t ON t.id_kategori = ak.id_kategori
                AND t.id_user = %s AND MONTH(t.tanggal) = %s AND YEAR(t.tanggal) = %s
            WHERE ak.id_anggaran = %s
            GROUP BY ak.id_anggaran_kategori, k.nama_kategori, ak.batas_nominal
            ORDER BY k.id_kategori ASC
        """, (id_user, hari_ini.month, hari_ini.year, id_anggaran))
        for row in cursor.fetchall():
            batas = float(row["batas_nominal"])
            terpakai = float(row["terpakai"])
            persen = round((terpakai / batas) * 100) if batas > 0 else 0
            progress_kategori.append({
                "id_anggaran_kategori": row["id_anggaran_kategori"],
                "nama_kategori": row["nama_kategori"],
                "batas_nominal": batas,
                "terpakai": terpakai,
                "persentase": persen
            })

    cursor.execute("SELECT * FROM kategori ORDER BY id_kategori ASC")
    kategori_list = cursor.fetchall()
    cursor.close()
    conn.close()

    return render_template(
        "anggaran.html",
        active_page="anggaran",
        user_nama=session.get("user_nama", "Mahasiswa"),
        kategori_list=kategori_list,
        progress_kategori=progress_kategori,
        **ringkasan
    )

@app.route("/anggaran/atur", methods=["POST"])
@login_required
def atur_anggaran():
    id_user = session["id_user"]
    hari_ini = date.today()
    total_anggaran = float(request.form.get("total_anggaran", 0))
    pengeluaran_tetap = float(request.form.get("pengeluaran_tetap", 0))

    if total_anggaran <= 0 or pengeluaran_tetap < 0 or pengeluaran_tetap >= total_anggaran:
        flash("Total anggaran harus > 0 dan pengeluaran tetap harus lebih kecil dari total anggaran.", "error")
        return redirect(url_for("anggaran"))

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO anggaran_bulanan (id_user, bulan, tahun, total_anggaran, pengeluaran_tetap)
        VALUES (%s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            total_anggaran = VALUES(total_anggaran),
            pengeluaran_tetap = VALUES(pengeluaran_tetap)
    """, (id_user, hari_ini.month, hari_ini.year, total_anggaran, pengeluaran_tetap))
    conn.commit()
    cursor.close()
    conn.close()
    flash("Anggaran bulanan berhasil disimpan.", "success")
    return redirect(url_for("anggaran"))

@app.route("/anggaran-kategori/atur", methods=["POST"])
@login_required
def atur_anggaran_kategori():
    id_user = session["id_user"]
    hari_ini = date.today()
    id_kategori = int(request.form.get("id_kategori"))
    batas_nominal = float(request.form.get("batas_nominal", 0))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT id_anggaran FROM anggaran_bulanan WHERE id_user = %s AND bulan = %s AND tahun = %s",
                   (id_user, hari_ini.month, hari_ini.year))
    ang = cursor.fetchone()
    if not ang:
        flash("Simpan anggaran bulanan terlebih dahulu.", "error")
        cursor.close()
        conn.close()
        return redirect(url_for("anggaran"))

    cursor.execute("""
        INSERT INTO anggaran_kategori (id_anggaran, id_kategori, batas_nominal)
        VALUES (%s, %s, %s)
        ON DUPLICATE KEY UPDATE batas_nominal = VALUES(batas_nominal)
    """, (ang["id_anggaran"], id_kategori, batas_nominal))
    conn.commit()
    cursor.close()
    conn.close()
    flash("Batas anggaran kategori berhasil diperbarui.", "success")
    return redirect(url_for("anggaran"))

@app.route("/anggaran-kategori/hapus/<int:id_ak>", methods=["POST"])
@login_required
def hapus_anggaran_kategori(id_ak):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM anggaran_kategori WHERE id_anggaran_kategori = %s", (id_ak,))
    conn.commit()
    cursor.close()
    conn.close()
    flash("Batas anggaran kategori dihapus.", "success")
    return redirect(url_for("anggaran"))

# --- HALAMAN 5: LAPORAN KEUANGAN ---
@app.route("/laporan")
@login_required
def laporan():
    id_user = session["id_user"]
    hari_ini = date.today()
    bulan_pilih = int(request.args.get("bulan", hari_ini.month))
    tahun_pilih = int(request.args.get("tahun", hari_ini.year))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    cursor.execute("""
        SELECT k.nama_kategori, COALESCE(SUM(t.nominal), 0) AS total
        FROM transaksi t
        JOIN kategori k ON t.id_kategori = k.id_kategori
        WHERE t.id_user = %s AND MONTH(t.tanggal) = %s AND YEAR(t.tanggal) = %s
        GROUP BY k.id_kategori, k.nama_kategori
        ORDER BY total DESC
    """, (id_user, bulan_pilih, tahun_pilih))
    rows = cursor.fetchall()

    total_bulan = sum(float(r["total"]) for r in rows)
    colors = ["#2F1B41", "#C62C60", "#FA8617", "#F9C823", "#7C5295"]
    kategori_chart = []
    segments = []
    acc = 0.0

    for idx, r in enumerate(rows):
        val = float(r["total"])
        persen = round((val / total_bulan) * 100, 1) if total_bulan > 0 else 0
        color = colors[idx % len(colors)]
        kategori_chart.append({
            "nama_kategori": r["nama_kategori"],
            "total": val,
            "persen": persen,
            "color": color
        })
        start = acc
        acc += persen
        segments.append(f"{color} {start}% {acc}%")

    conic_css = ", ".join(segments) if segments else "#e2e8f0 0% 100%"

    cursor.execute("""
        SELECT tanggal, SUM(nominal) AS total_harian
        FROM transaksi
        WHERE id_user = %s AND MONTH(tanggal) = %s AND YEAR(tanggal) = %s
        GROUP BY tanggal
    """, (id_user, bulan_pilih, tahun_pilih))
    harian_rows = cursor.fetchall()
    hari_terhemat = min((float(h["total_harian"]) for h in harian_rows), default=0)
    pembagi_hari = hari_ini.day if (bulan_pilih == hari_ini.month and tahun_pilih == hari_ini.year) else calendar.monthrange(tahun_pilih, bulan_pilih)[1]
    rata_harian = total_bulan / max(1, pembagi_hari)

    if kategori_chart:
        top = kategori_chart[0]
        rekomendasi_ai = (
            f"{session.get('user_nama', 'Vicky')}, kategori terbesar bulan ini adalah {top['nama_kategori']} "
            f"(Rp {int(top['total']):,}".replace(",", ".") + f" atau {top['persen']}%). "
            f"Selalu catat pengeluaran kecil seperti parkir & print agar sisa anggaran tetap aman hingga akhir bulan!"
        )
    else:
        rekomendasi_ai = "Belum ada transaksi bulan ini. Mulai catat pengeluaran harianmu untuk mendapatkan analisis hemat."

    cursor.close()
    conn.close()

    return render_template(
        "laporan.html",
        active_page="laporan",
        user_nama=session.get("user_nama", "Mahasiswa"),
        daftar_bulan=NAMA_BULAN,
        bulan_pilih=bulan_pilih,
        tahun_pilih=tahun_pilih,
        total_bulan=total_bulan,
        kategori_chart=kategori_chart,
        conic_css=conic_css,
        rata_harian=rata_harian,
        hari_terhemat=hari_terhemat,
        rekomendasi_ai=rekomendasi_ai
    )

@app.route("/laporan/ekspor")
@login_required
def ekspor_csv():
    id_user = session["id_user"]
    hari_ini = date.today()
    bulan = int(request.args.get("bulan", hari_ini.month))
    tahun = int(request.args.get("tahun", hari_ini.year))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT t.tanggal, t.nama_toko, k.nama_kategori, t.metode, t.sumber_input, t.nominal, t.catatan
        FROM transaksi t
        JOIN kategori k ON t.id_kategori = k.id_kategori
        WHERE t.id_user = %s AND MONTH(t.tanggal) = %s AND YEAR(t.tanggal) = %s
        ORDER BY t.tanggal ASC
    """, (id_user, bulan, tahun))
    rows = cursor.fetchall()
    cursor.close()
    conn.close()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Tanggal", "Toko", "Kategori", "Metode", "Sumber Input", "Nominal (Rp)", "Catatan"])
    for r in rows:
        writer.writerow([r["tanggal"], r["nama_toko"] or "-", r["nama_kategori"], r["metode"], r["sumber_input"], r["nominal"], r["catatan"] or "-"])

    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename=Laporan_SAVE-US_{bulan}_{tahun}.csv"}
    )

if __name__ == "__main__":
    app.run(debug=True)
