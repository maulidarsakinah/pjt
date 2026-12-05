"""
publisher.py

Simulator perangkat RTCU/flowmeter SPAM untuk uji lokal pipeline HydroTrack.
Memutar ulang (replay) payload asli dari payload.jsonl ke broker MQTT, dalam
bentuk MENTAH seperti alat di lapangan, sehingga logika subscriber terpakai:
    vcc, battery : string titik desimal   "24.00"  -> subscriber: string_float_dot
    vout_solar   : string koma desimal    "21,22"  -> subscriber: string_float_comma
    flow, velocity float; totalizer, unitTotal integer
Hanya _terminalTime yang disesuaikan: waktu simulasi (WIB).

Perilaku yang disesuaikan dengan subscriber:
    - Tick selaras kelipatan interval (:00, :05, ...) dan _terminalTime = waktu tick,
      jadi tiap menit kalender berisi tepat 12 sample (window agregasi lengkap).
    - Saat dataset diulang, totalizer DISAMBUNG (tidak mundur ke 805020), supaya
      totalizer_delta di subscriber tidak negatif. CONTINUE_TOTALIZER=0 = replay apa adanya.

KONFIGURASI (environment variable, semua opsional)
    BROKER_HOST         default "localhost"
    BROKER_PORT         default 1883
    TOPIC               default "data/flowmeter/bsolo/bs03"
    PUBLISH_INTERVAL    default 5 (detik)
    DATASET_PATH        default payload.jsonl di folder file ini
    START_INDEX         default 0
    LOOP                default 1 (0 = berhenti saat dataset habis)
    CONTINUE_TOTALIZER  default 1
    TIME_STYLE          default "space"
        space     -> 2026-10-22 10:00:05              (format normal)
        iso       -> 2026-10-22T10:00:05+07:00        (ISO 8601 + offset)
        malformed -> " + 2026-10-22+10:00:05"         (cacat firmware asli; dibersihkan
                                                       lalu diproses oleh subscriber)
    DRY_RUN             1 = cetak payload saja, tanpa broker

Catatan: QoS 0 (kesepakatan proyek). Publisher memakai MQTT 3.1.1 seperti subscriber.
Subscriber di topic: data/flowmeter/bsolo/#  (atau topic yang sama persis).
"""

import json
import math
import os
import sys
import time
from datetime import datetime, timedelta, timezone

WIB = timezone(timedelta(hours=7))
HERE = os.path.dirname(os.path.abspath(__file__))

BROKER_HOST = os.environ.get("BROKER_HOST", "localhost")
BROKER_PORT = int(os.environ.get("BROKER_PORT", "1883"))
TOPIC = os.environ.get("TOPIC", "data/flowmeter/bsolo/bs03")
INTERVAL = float(os.environ.get("PUBLISH_INTERVAL", "5"))
DATASET_PATH = os.environ.get("DATASET_PATH", os.path.join(HERE, "payload.jsonl"))
START_INDEX = int(os.environ.get("START_INDEX", "0"))
LOOP = os.environ.get("LOOP", "1") == "1"
CONTINUE_TOTALIZER = os.environ.get("CONTINUE_TOTALIZER", "1") == "1"
TIME_STYLE = os.environ.get("TIME_STYLE", "space")
DRY_RUN = os.environ.get("DRY_RUN", "0") == "1"

TIME_FORMATS = {
    "space": lambda d: d.strftime("%Y-%m-%d %H:%M:%S"),
    "iso": lambda d: d.isoformat(timespec="seconds"),
    "malformed": lambda d: d.strftime(" + %Y-%m-%d+%H:%M:%S"),
}


def log(msg):
    print(f"[{datetime.now(WIB):%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


def load_dataset(path):
    rows = []
    with open(path, "r", encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError as e:
                    sys.exit(f"Dataset rusak di baris {n}: {e}")
    if not rows:
        sys.exit(f"Dataset kosong: {path}")
    return rows


def build_payload(row, terminal_time):
    """Payload mentah, urutan field seperti perangkat asli."""
    return {
        "_terminalTime": terminal_time,
        "_groupName": row["_groupName"],
        "idStation": row["idStation"],
        "vcc": f"{row['vcc']:.2f}",
        "battery": f"{row['battery']:.2f}",
        "vout_solar": f"{row['vout_solar']:.2f}".replace(".", ","),
        "flow": row["flow"],
        "velocity": row["velocity"],
        "totalizer": row["totalizer"],
        "unitTotal": row["unitTotal"],
    }


def row_stream(rows, start_index=0, loop=True, continue_totalizer=True):
    """Generator (index, row). Sambung totalizer tiap dataset diulang."""
    offset = 0
    index = start_index
    while True:
        if index >= len(rows):
            if not loop:
                return
            if continue_totalizer:
                offset += rows[-1]["totalizer"] - rows[0]["totalizer"]
            index = 0
        row = dict(rows[index])
        row["totalizer"] += offset
        yield index, row
        index += 1


def run(publish, rows, clock=time, max_ticks=0):
    """Loop utama. publish(topic, text) -> bool. clock punya time() dan sleep()."""
    fmt = TIME_FORMATS[TIME_STYLE]
    stream = row_stream(rows, START_INDEX, LOOP, CONTINUE_TOTALIZER)
    next_tick = math.ceil(clock.time() / INTERVAL) * INTERVAL
    ticks = 0
    while True:
        while (wait := next_tick - clock.time()) > 0:
            clock.sleep(min(wait, 0.25))

        late = clock.time() - next_tick
        if late >= INTERVAL:                       # tertahan (mis. laptop sleep)
            missed = int(late // INTERVAL)
            for _ in range(missed):                # proses fisik jalan terus
                next(stream, None)
            next_tick += missed * INTERVAL
            log(f"Tertinggal {late:.0f}s, melewati {missed} tick (tidak dikirim ulang)")

        item = next(stream, None)
        if item is None:
            log("Dataset habis, berhenti (LOOP=0).")
            return
        index, row = item
        payload = build_payload(row, fmt(datetime.fromtimestamp(next_tick, WIB)))
        ok = publish(TOPIC, json.dumps(payload))
        log(f"{'Published' if ok else 'GAGAL publish'} #{index} | {payload['_terminalTime']} "
            f"| totalizer={payload['totalizer']} | flow={payload['flow']}")

        ticks += 1
        if max_ticks and ticks >= max_ticks:
            return
        next_tick += INTERVAL


def make_client():
    import paho.mqtt.client as mqtt
    kw = dict(client_id="rtcu-simulator", protocol=mqtt.MQTTv311)
    if hasattr(mqtt, "CallbackAPIVersion"):                      # paho 2.x
        client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2, **kw)
    else:                                                         # paho 1.x
        client = mqtt.Client(**kw)

    def on_connect(client, userdata, flags, rc, *extra):
        failed = rc.is_failure if hasattr(rc, "is_failure") else rc != 0
        log(f"Gagal connect: {rc}" if failed else f"Terhubung ke {BROKER_HOST}:{BROKER_PORT}")

    client.on_connect = on_connect
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    return client, mqtt


def main():
    if TIME_STYLE not in TIME_FORMATS:
        sys.exit(f"TIME_STYLE tidak dikenal: {TIME_STYLE} (pilih: {', '.join(TIME_FORMATS)})")
    rows = load_dataset(DATASET_PATH)
    if not 0 <= START_INDEX < len(rows):
        sys.exit(f"START_INDEX {START_INDEX} di luar rentang 0..{len(rows) - 1}")

    log(f"Simulasi RTCU: {len(rows)} baris | topic={TOPIC} | interval={INTERVAL}s | "
        f"TIME_STYLE={TIME_STYLE} | LOOP={int(LOOP)} | CONTINUE_TOTALIZER={int(CONTINUE_TOTALIZER)}")

    client = None
    if DRY_RUN:
        def publish(topic, text):
            print(f"{topic} {text}", flush=True)
            return True
    else:
        client, mqtt = make_client()
        for attempt in range(1, 11):
            try:
                client.connect(BROKER_HOST, BROKER_PORT, keepalive=60)
                break
            except OSError as e:
                log(f"Broker belum bisa dihubungi ({e}), percobaan {attempt}/10")
                time.sleep(5)
        else:
            sys.exit("Gagal terhubung ke broker. Periksa broker, firewall, BROKER_HOST.")
        client.loop_start()

        def publish(topic, text):
            return client.publish(topic, text, qos=0).rc == mqtt.MQTT_ERR_SUCCESS

    log("Ctrl+C untuk berhenti (= simulasi perangkat mati)")
    try:
        run(publish, rows)
    except KeyboardInterrupt:
        log("Dihentikan oleh user")
    finally:
        if client:
            client.disconnect()
            client.loop_stop()
        log("Selesai.")


if __name__ == "__main__":
    main()
