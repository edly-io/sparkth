import "@testing-library/jest-dom/vitest";

// jsdom lays nothing out, so it has no scrollIntoView; scrolling does nothing in tests.
Element.prototype.scrollIntoView = () => {};
