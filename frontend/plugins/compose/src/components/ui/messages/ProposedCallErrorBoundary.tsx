"use client";

import { Component, type ErrorInfo, type ReactNode } from "react";

interface ProposedCallErrorBoundaryProps {
  children: ReactNode;
  /** Shown in place of the children once they failed to load or render. */
  fallback: ReactNode;
}

interface ProposedCallErrorBoundaryState {
  failed: boolean;
}

/**
 * Contains a plugin's proposed-call view, so a view that fails to load or render shows the generic
 * block instead of taking down the whole Compose page.
 */
export class ProposedCallErrorBoundary extends Component<
  ProposedCallErrorBoundaryProps,
  ProposedCallErrorBoundaryState
> {
  state: ProposedCallErrorBoundaryState = { failed: false };

  static getDerivedStateFromError(): ProposedCallErrorBoundaryState {
    return { failed: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("compose: the proposed-call view failed", error, info.componentStack);
  }

  render() {
    return this.state.failed ? this.props.fallback : this.props.children;
  }
}
