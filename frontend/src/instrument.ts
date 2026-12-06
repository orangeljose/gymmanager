import React from 'react';
import * as Sentry from '@sentry/react';
import {
  createRoutesFromChildren,
  matchRoutes,
  useLocation,
  useNavigationType,
} from 'react-router-dom';

const dsn = import.meta.env.VITE_SENTRY_DSN as string | undefined;
const apiUrl = import.meta.env.VITE_API_URL as string | undefined;
const apiOrigin = apiUrl ? apiUrl.replace(/\/api\/?$/, '') : undefined;

if (dsn) {
  Sentry.init({
    dsn,
    // Envía los eventos por nuestro propio dominio para que los ad-blockers
    // no bloqueen sentry.io (Vercel lo reenvía; Vite lo proxya en dev).
    tunnel: '/sentry-tunnel',
    environment: (import.meta.env.VITE_ENVIRONMENT as string) || 'development',
    release: import.meta.env.VITE_SENTRY_RELEASE as string | undefined,
    integrations: [
      Sentry.reactRouterBrowserTracingIntegration({
        useEffect: React.useEffect,
        useLocation,
        useNavigationType,
        createRoutesFromChildren,
        matchRoutes,
      }),
    ],
    tracesSampleRate: Number(import.meta.env.VITE_SENTRY_TRACES_SAMPLE_RATE || 0),
    tracePropagationTargets: ['localhost', ...(apiOrigin ? [apiOrigin] : [])],
    // No enviar identidad, bodies ni cookies de clientes.
    dataCollection: { userInfo: false },
    beforeSend(event) {
      if (event.request) {
        delete event.request.data;
        delete event.request.cookies;
      }
      return event;
    },
  });
}
