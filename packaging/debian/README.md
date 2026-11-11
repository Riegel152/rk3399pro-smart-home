# Debian package notes

`tools/build_software_package.py --target deb` builds `smarthome-ai_2.0.12_arm64.deb`
without requiring `dpkg-deb`; it creates the Debian `ar` archive directly.

Install on RK3399Pro:

```bash
sudo dpkg -i smarthome-ai_2.0.12_arm64.deb
```
