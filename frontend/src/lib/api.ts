/**
 * Backend API client — public entry point (`import { … } from '$lib/api'`).
 *
 * Implementation is split by domain under `./api/`. To add an endpoint, put it in
 * the matching module (or create a new one and re-export it here).
 */
export * from './api/client';
export * from './api/species';
export * from './api/projects';
export * from './api/workflow';
export * from './api/files';
export * from './api/members';
export * from './api/admin';
export * from './api/structures';
export * from './api/tools';
