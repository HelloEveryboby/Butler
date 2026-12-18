/** service worker 里 `importScripts` 不是 DOM lib 的一部分，补一条声明。 */
declare function importScripts(...urls: string[]): void;
