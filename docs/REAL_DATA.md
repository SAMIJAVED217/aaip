# Connecting real data

AAIP can receive real photos, sensor readings, drone positions, data files and camera snapshots. It only receives:
nothing here can control a device or an aircraft.

| You have | Use | Where |
|---|---|---|
| Drone or phone photos | Upload; GPS and time are read from the file | Aerial Data Center → **Upload imagery** |
| A sensor, weather station or drone that can send HTTP | Device key and the readings address | Fleet → **Connect real data** |
| Logged readings or a flight log | CSV import | Source details → **Import CSV** |
| A camera or video stream | Snapshots every few seconds | [`tools/camera_bridge.py`](../tools/camera_bridge.py) |

Registering devices, importing files and replacing keys needs the **Administrator** role. Only connect data and cameras
you are authorised to use.

> **Keep real and demo data apart.** The Harborline demo organisation mixes in simulated weather and tides, and its
> planning and risk indicators use whichever reading is newest. Try real data in the second demo organisation
> (`admin@northwind.demo`), which has no simulator.

## Photos

You can select several photos at once. For each one AAIP reads, when present: GPS position, capture time, camera
model, GPS altitude, and DJI height above take-off and camera angle. Photos with a position appear on the map, and are
assigned to a monitored area that contains them.

- Values you type in the form win over values in the file.
- If a photo records a time without a time zone, AAIP shows it but does not guess the zone. Enter the time yourself.
- Photo metadata can be edited by anyone, so it is recorded as coming *from the file*, not as verified fact.
- Limits: 15 MB and 40 megapixels per photo by default (`AAIP_MAX_UPLOAD_MB`, `AAIP_MAX_IMAGE_MEGAPIXELS`). The upload
  form also checks 15 MB.

A single GPS point places the photo on the map; it does not make the image a map. Change detection still needs two
images showing the same view.

## Sensors and drone positions

1. As an administrator, open **Drone & Sensor Fleet → Connect real data** and create the source.
2. Save the device key. It is shown once; AAIP stores only a hash.
3. Have the device send readings:

```powershell
$body = @{ readings = @(@{ recorded_at = (Get-Date).ToUniversalTime().ToString("o"); values = @{ temp_c = 21.5; wind_mps = 4.2 } }) } | ConvertTo-Json -Depth 5
Invoke-RestMethod -Method Post -Uri "http://localhost:3000/api/ingest/SRC-XXXX/readings" -Headers @{ "X-Device-Key" = $env:AAIP_DEVICE_KEY } -ContentType "application/json" -Body $body
```

Accepted fields (units are fixed):

| Kind | Source type | Fields |
|---|---|---|
| `weather` | Weather station | `temp_c`, `rh_pct`, `wind_mps`, `wind_from_deg`, `rain_mm` (since the previous reading), `rain_mm_h`, `pressure_hpa` |
| `sensor` | Environmental sensor | Any numeric fields, up to 20 |
| `tide` | Environmental sensor | `level_m` (required) |
| `soil` | Environmental sensor | `moisture_pct` (required), `surface_temp_c` |
| `drone_position` | Drone position | `callsign`, `lat`, `lon` (required), `battery_pct`, `alt_m`, `speed_mps`, `heading_deg`, `state` |

`kind` is optional when it is the first one listed for that source type. `lat` and `lon` sit beside `values`, not inside.

- Times need a UTC offset (`Z` or `+09:00`). Times more than 5 minutes in the future are rejected.
- Up to 500 readings per request, 1 MB, 120 requests per minute per source.
- Sending the same reading again is safe: a repeat with the same time is counted as a duplicate and not stored.
- Good readings in a batch are kept; bad ones are returned with the reason.

## CSV files

The first row must contain column names. One column must be the time: `recorded_at`, `timestamp`, `datetime`,
`date_time` or `time`, in ISO format such as `2026-01-31 09:30:00`. Other columns use the field names above; common
alternatives such as `latitude`, `longitude` and `battery` also work. Remove or rename columns that aren't listed.

```csv
time,latitude,longitude,alt_m,battery
2026-01-31 09:30:00,30.0010,-139.9850,60,92
2026-01-31 09:30:05,30.0012,-139.9848,60,
```

**Check file** shows what would be imported and which rows have problems, before anything is saved. Empty cells mean
"not measured", never zero. Limits: 10 MB and 50,000 rows. Importing an old file does not make a source look live.

## Cameras and video

AAIP shows snapshots, not continuous video. The camera helper runs on a computer that can reach the camera and sends a
picture every few seconds. The camera's address and password stay on that computer.

```powershell
pip install opencv-python-headless
$env:AAIP_DEVICE_KEY = "the key you saved"
python tools/camera_bridge.py --video "rtsp://camera-address/stream" --source SRC-XXXX --every 5
```

`--video` also accepts a webcam number (`0`) or a video file. When a video *file* is used, snapshots carry the time
they were sent, not the time the video was filmed.

AAIP keeps only the newest snapshot. Open the source and choose **Save as evidence** to keep one permanently. Cameras
that can post a JPEG themselves can send it straight to `/api/ingest/SRC-XXXX/frame` with the `X-Device-Key` header.

## Devices on other computers

The local Docker setup may be limited to this PC (`FRONTEND_PORT=127.0.0.1:3000`). Devices elsewhere cannot reach it
then. Before opening it to a network, deploy it with HTTPS and without the public demo accounts; see
[DEPLOYMENT.md](DEPLOYMENT.md). Over plain `http://` the device key can be read by others on the network.

## Not supported yet

Continuous video and video analysis, MQTT, direct connections to DJI or other vendor clouds, binary drone logs (export
them to CSV), thermal temperature values, and GeoTIFF map positions. Outside demo organisations, alerts such as "source
is stale" are not yet re-checked automatically; source health itself is always current.
