'use strict';

self.addEventListener('install', event => {
  event.waitUntil(self.skipWaiting());
});

self.addEventListener('activate', event => {
  event.waitUntil(self.clients.claim());
});

function showAlertNotification(payload) {
  const title = payload.title || 'Maris Maritime Alert';
  const options = {
    body: payload.body || '',
    tag: payload.tag || payload.alert_id || 'maris-alert',
    requireInteraction: Boolean(payload.requireInteraction),
    silent: Boolean(payload.silent),
    data: {
      action_url: payload.action_url || '/',
      alert_id: payload.alert_id || null,
      tier: payload.tier || null,
    },
  };
  return self.registration.showNotification(title, options);
}

self.addEventListener('push', event => {
  let payload = {};
  try {
    payload = event.data ? event.data.json() : {};
  } catch {
    payload = {body: event.data ? event.data.text() : ''};
  }
  event.waitUntil(showAlertNotification(payload));
});

self.addEventListener('message', event => {
  if (event.data && event.data.type === 'SHOW_NOTIFICATION' && event.data.notification) {
    event.waitUntil(showAlertNotification(event.data.notification));
  }
});

self.addEventListener('notificationclick', event => {
  event.notification.close();
  const targetUrl = (event.notification.data && event.notification.data.action_url) || '/';
  event.waitUntil(
    self.clients.matchAll({type: 'window', includeUncontrolled: true}).then(clientList => {
      for (const client of clientList) {
        if ('focus' in client) {
          client.focus();
          if (targetUrl && 'navigate' in client && !client.url.endsWith(targetUrl)) {
            return client.navigate(targetUrl);
          }
          return client;
        }
      }
      return self.clients.openWindow ? self.clients.openWindow(targetUrl) : undefined;
    })
  );
});
