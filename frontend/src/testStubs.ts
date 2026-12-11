export class IdleObserver {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

export interface ReportedSize {
  width: number;
  height: number;
}

// A ResizeObserver that reports what `size` returns when an element is observed.
// A layout that waits for a measured box then renders in jsdom.
// A test changes the size it reports by returning a different value.
export function sizedObserver(size: () => ReportedSize): typeof ResizeObserver {
  return class SizedObserver {
    private readonly callback: ResizeObserverCallback;
    constructor(callback: ResizeObserverCallback) {
      this.callback = callback;
    }
    observe(): void {
      this.callback([{ contentRect: size() } as ResizeObserverEntry], this as unknown as ResizeObserver);
    }
    unobserve(): void {}
    disconnect(): void {}
  };
}
