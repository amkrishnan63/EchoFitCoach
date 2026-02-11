# EchoFit Desktop UI (Milestone 7)

Fix for IMU danger flags not appearing:
- Uses **strict boolean parsing** for danger flags (handles bool/int/float/"true"/"false")
- Displays danger flags as **✓ / —** (avoids the ⚠ glyph issue)
- Adds a small **debug line** in the UI log on every REP_RESULT showing the raw received values
  for `danger_forward` and `danger_backward` (so we can verify what the Pi actually sent).

Depth/lockout behavior unchanged.

Run:
```bash
pip install -r requirements.txt
python run_app.py
```
