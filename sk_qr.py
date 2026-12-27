"""Generate a QR image locally for a Spotify Jam invite."""
import io


def qr_png(text, size=240):
    """Render a QR with integer-sized modules, including a four-module margin."""
    import segno
    qr = segno.make_qr(text, error='m')
    scale = max(1, size // qr.symbol_size(border=4)[0])
    data = io.BytesIO()
    qr.save(data, kind='png', scale=scale, border=4, dark='black', light='white')
    return data.getvalue()
