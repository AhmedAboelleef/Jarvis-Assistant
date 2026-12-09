import '@testing-library/jest-dom/vitest';

// jsdom does not implement HTMLCanvasElement.getContext, scrollIntoView, URL.createObjectURL, or Audio playback
Object.defineProperty(HTMLCanvasElement.prototype, 'getContext', {
  value: () => null,
});

if (!Element.prototype.scrollIntoView) {
  Element.prototype.scrollIntoView = () => {};
}

if (!URL.createObjectURL) {
  URL.createObjectURL = () => 'blob:mock-audio';
}

if (!URL.revokeObjectURL) {
  URL.revokeObjectURL = () => {};
}

Object.defineProperty(HTMLMediaElement.prototype, 'play', {
  configurable: true,
  value: async () => {},
});

Object.defineProperty(HTMLMediaElement.prototype, 'pause', {
  configurable: true,
  value: () => {},
});
