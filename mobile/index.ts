import { registerRootComponent } from 'expo';

import App from './App';

// registerRootComponent 会在 Expo Go 和原生构建里都把 App 挂到 main 上
registerRootComponent(App);
