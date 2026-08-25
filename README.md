# KikeLoader

Windows app that signs `.ipa` / `.tipa` files with **your Apple ID** and installs them over USB onto your iPhone (including **iPhone 16 / iOS 20–26.6**).

iOS 26 cannot run TrollStore. A `.tipa` is treated as a renamed IPA: it is re-signed and installed the same way as an `.ipa`. There is no permanent unsigned install.

## What you need

1. Windows 10/11
2. Python 3.11+ (3.13 is what we test)
3. [Apple Devices](https://apps.microsoft.com/detail/9np83lwlpz9k) from the Microsoft Store (or iTunes) — USB drivers
4. An Apple ID (free is fine: apps last **7 days** and you can have **3** at once; a paid developer account lasts about a year)
5. A USB-C data cable
6. On the iPhone: tap **Trust This Computer**, then **Settings → Privacy & Security → Developer Mode**

Visual C++ Build Tools are **not** required.

## Build

Clone the repo, then from PowerShell:

```powershell
git clone https://github.com/hahayeit/Kike-Loader-IOS-20-26.6.git
cd Kike-Loader-IOS-20-26.6
powershell -ExecutionPolicy Bypass -File scripts\bootstrap.ps1
```

`bootstrap.ps1` will:

1. Create `.venv` with Python 3.13
2. Install this package editable (`pip install -e . --no-deps`)
3. Install runtime deps from `requirements.txt`
4. Install `pymobiledevice3` with `--no-deps` (avoids compiling `lzfse`)
5. Download `vendor/zsign.exe` from the official [zsign](https://github.com/zhlynn/zsign) Windows release
6. Run `python -m kikeloader doctor`

Then start the app:

```powershell
.\.venv\Scripts\python -m kikeloader
```

### Build by hand

```powershell
cd Kike-Loader-IOS-20-26.6
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -U pip
pip install -e . --no-deps
pip install -r requirements.txt
pip install pymobiledevice3 --no-deps
python -m kikeloader fetch-zsign
python -m kikeloader doctor
python -m kikeloader
```

Do **not** `pip install pymobiledevice3` without `--no-deps` unless you have Visual C++. KikeLoader only uses lockdown + installation_proxy, so the native `lzfse` extra is not required.

`fetch-zsign` writes `vendor/zsign.exe`. Signing for iOS 26 uses SHA-256-only code directories (`zsign -2`). That binary is not stored in git; every checkout must fetch it.

Optional drag-and-drop on the window:

```powershell
pip install tkinterdnd2
```

On first Apple ID sign-in, anisette (local device identity libraries) may download once. After that it stays under your user AppData folder.

## Use

1. Plug in the iPhone, unlock it, tap Trust.
2. Sign in with your Apple ID (2FA code if Apple asks).
3. Drop an `.ipa` or `.tipa` and click **Sideload**.
4. On the phone: **Settings → General → VPN & Device Management** → trust the developer profile.

Your Apple ID is sent **only to Apple** (Grand Slam login and `developerservices2.apple.com`, the same APIs Xcode uses). It is stored in Windows Credential Manager. Anisette (device identity) is generated locally.

## Limits (Apple, not KikeLoader)

- Free Apple ID: signatures expire in 7 days — use **Refresh**
- Free Apple ID: 3 sideloaded apps per iPhone
- About 10 new App IDs per week
- Encrypted App Store IPAs cannot be re-signed

## Commands

| Command | Action |
|---|---|
| `python -m kikeloader` | Open the app |
| `python -m kikeloader doctor` | Check Python, zsign, USB drivers, pairing, Developer Mode |
| `python -m kikeloader fetch-zsign` | Download `vendor/zsign.exe` |

## License

[GPL-3.0-or-later](LICENSE) because this program uses [pymobiledevice3](https://github.com/doronz88/pymobiledevice3).

KikeLoader is not affiliated with Apple. Only install software you are allowed to run.
