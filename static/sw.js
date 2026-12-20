// Service worker minimal : Chrome l'exige pour proposer « Installer l'application ». Aucune mise en cache : la page vient toujours du PC.
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', () => {});   // réseau direct
