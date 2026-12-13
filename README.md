# ![GNSS Satellite Navigation](docs/gnss.svg)

Replay a u-blox ZED-F9P recording in MRTKLIB to trace the route, see which satellites were visible, and compare signal strength. The [combined UBX recording](gnss-logs/f9p-20261213-1915-2016-combined.ubx) is included, so you can follow along without a receiver.

## 1. Start MRTKLIB

With Docker and Docker Compose installed and Docker running, open a terminal in the repository root alongside [compose.yaml](compose.yaml).

```sh
docker compose up 
docker compose cp gnss-logs/f9p-20261213-1915-2016-combined.ubx mrtklib:/workspace/
```

The first command starts MRTKLIB on [localhost:8080](http://localhost:8080). The second copies the recording into the persistent Docker volume. You can skip the copy on later runs unless the recording changes.

## 2. Open Monitor and start Stream 1

1. Open [MRTKLIB Console](http://localhost:8080) and check for **API: OK**.
2. Click **Real-time** at the top left.
3. Click **Monitor** at the top right, between **Streams** and **Tools**. You can skip the separate **Streams** tab for file playback.

   [![Monitor button outlined in yellow between Streams and Tools](docs/monitor-guide.svg)](docs/monitor-guide.svg)

4. Find **Stream 1** in the left panel. Click **+ Add Stream** only if the panel is empty. If the stream is running, click its square stop button to edit the settings.
5. Open the **Input** dropdown and select **File**.
6. Click the text field to the right of **File** and paste the container path below.

   ```text
   /workspace/f9p-20261213-1915-2016-combined.ubx
   ```

7. Open **Playback** and choose **All at once**.

8. Click the green **▶ Start All** button above **Stream 1**. If you have multiple streams and only want this recording, click **▶** on the **Stream 1** card instead.

Use the path inside the container. If MRTKLIB cannot open the file, run `docker compose exec mrtklib ls -lh /workspace/` and repeat the copy if the recording is missing.

## 3. View the replay

In the right panel, click **Chart**. Make sure **2D** and **Sky / SNR** are checked to see the route, satellite positions, and signal strength bars.

With **All at once**, playback can finish quickly. **END OF FILE** means MRTKLIB reached the end of the recording. For this file, expect about **13.9 MiB** read and **3,249 epochs** on the chart.

To watch the route unfold, click **Stop All**, change **Playback** to **Real time** or **10× real time**, then click **Start All** again.

## Stop MRTKLIB

Run `docker compose down` to remove the container and keep the recording in the workspace volume.
