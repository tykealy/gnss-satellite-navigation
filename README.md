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

## Set up the Python environment

### Install uv

On macOS or Linux, run the installer in a terminal.

```sh
curl -LsSf https://astral.sh/uv/install.sh | sh
```

On Windows, run the installer in PowerShell.

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Open a new terminal and run `uv --version` to confirm the installation. [Other ways to install uv](https://docs.astral.sh/uv/getting-started/installation/)

### Create the project environment

From the root of your checkout, run the following commands.

```sh
uv sync --locked
uv run --locked python --version
```

uv uses the Python 3.12 version specified in [`.python-version`](.python-version) and downloads it if needed. It creates `.venv` and installs the dependencies from [`uv.lock`](uv.lock), including `ipykernel` for notebooks. The second command should print `Python 3.12.x`. [How uv manages Python versions](https://docs.astral.sh/uv/guides/install-python/)

### Run the tests

From the repository root, run the same command GitHub Actions runs on pushes and pull requests:

```sh
uv run --locked python -m unittest discover -s tests -v
```

### Run the notebook or recorder

In VS Code, install the Python and Jupyter extensions and open the repository folder. Open [the exploration notebook](notebook/explore.ipynb), choose **Select Kernel → Python Environments**, and select the project's `.venv`. [VS Code kernel selection](https://code.visualstudio.com/docs/datascience/jupyter-kernel-management)

To check the GNSS recorder's options, run this from the repository root.

```sh
uv run --locked python tools/record_gnss.py --help
```

Run `uv sync --locked` again after pulling changes to `uv.lock`. To add a project dependency, use `uv add <package>`. For a development-only dependency, use `uv add --dev <package>`. Commit both `pyproject.toml` and `uv.lock` when dependencies change.

### Plot GPS satellites during the campus walk

After `uv sync --locked`, open [the satellite plotting notebook](lib/plot-satellite-positions.ipynb) with the project's `.venv` kernel and run all cells. It uses the existing L1 satellite-state export to show a skyplot, a world ground-track map, a 3D replay, and elevation over time. The map's basemap needs an internet connection.

The receiver marker and viewing angles use the fixed approximate position in `campus.obs`. Hover for GPS observation times and use the 3D slider to replay sampled epochs from the recording.

### Replay the walk in a browser

From the repository root, start a local static server:

```sh
python3 -m http.server 8000 --bind 127.0.0.1
```

Open [the 3D replay](http://127.0.0.1:8000/web/). Drag the timeline to any L1 observation epoch, use the step buttons for individual observations, or press **Play** to run at the chosen speed. Drag the globe to rotate it and select a satellite ID to inspect its angles, ellipsoidal altitude, and slant range from the approximate campus receiver.

The page reads the checked-in campus recording directly. It needs WebGL and an internet connection to load Three.js; the Earth texture is bundled from the [Three.js examples](https://threejs.org/examples/textures/planets/earth_atmos_2048.jpg).
