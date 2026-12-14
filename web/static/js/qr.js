'use strict';

const qr = document.getElementById('qr');
if (qr) {
  try {
    new QRCode(qr, {
      text: qr.dataset.url, width: 192, height: 192,
      colorDark: '#1c1b19', colorLight: '#ffffff'
    });
  } catch {
    qr.textContent = 'QR-код недоступен. Скопируйте ссылку вручную.';
  }
}
