import { marker } from './hmr-content.js';

const output = document.querySelector('#counters');
document.querySelector('#hmr').textContent = marker;
if (import.meta.hot) {
  import.meta.hot.accept('./hmr-content.js', module => {
    if (module) document.querySelector('#hmr').textContent = module.marker;
  });
}
document.querySelector('#http').onclick = async () => {
  try {
    const response = await fetch('/api/test');
    output.textContent = `${response.status} ${await response.text()}`;
  } catch { output.textContent = 'HTTP request failed'; }
};
let socket;
document.querySelector('#ws').onclick = () => {
  if (socket?.readyState === WebSocket.OPEN) return socket.send('counter');
  const url = new URL('/api/ws', location.href);
  url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
  socket = new WebSocket(url);
  socket.onopen = () => socket.send('counter');
  socket.onmessage = event => { output.textContent = event.data; };
  socket.onerror = () => { output.textContent = 'WebSocket failed'; };
};
