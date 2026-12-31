import { describe, it, expect } from "vitest";
import { screen } from "@testing-library/react";

import { renderWithIntl } from "@/lib/testing/intl";
import { HtmlPreview } from "@/plugins/storyboard/src/components/ui/HtmlPreview";
import en from "@/plugins/storyboard/src/i18n/en.json";

function renderHtml(html: string) {
  return renderWithIntl(<HtmlPreview html={html} />, en);
}

describe("HtmlPreview", () => {
  it("keeps the formatting and links the renderer writes", () => {
    renderHtml(
      "<h2>Moves</h2><p>A <strong>bold</strong>, <em>slanted</em>, <u>under</u> and <s>struck</s> word<br>" +
        'with a <a href="https://example.com/rules">link</a>.</p><ul><li>One</li></ul><ol><li>Two</li></ol>' +
        "<table><tbody><tr><td>Cell</td></tr></tbody></table><hr>",
    );

    expect(screen.getByRole("heading", { level: 2, name: "Moves" })).toBeInTheDocument();
    expect(screen.getByText("bold").tagName).toBe("STRONG");
    expect(screen.getByText("slanted").tagName).toBe("EM");
    expect(screen.getByText("under").tagName).toBe("U");
    expect(screen.getByText("struck").tagName).toBe("S");
    expect(screen.getByRole("link", { name: "link" })).toHaveAttribute(
      "href",
      "https://example.com/rules",
    );
    expect(screen.getByText("One").closest("ul")).not.toBeNull();
    expect(screen.getByText("Two").closest("ol")).not.toBeNull();
    expect(screen.getByText("Cell").tagName).toBe("TD");
    expect(screen.getByRole("separator")).toBeInTheDocument();
  });

  it("keeps superscript, subscript and the spans of a table cell", () => {
    renderHtml(
      '<p>x<sup>2</sup> and H<sub>2</sub>O</p><table><tbody><tr><td colspan="2" rowspan="3">Wide</td></tr></tbody></table>',
    );

    expect(screen.getByText("2", { selector: "sup" }).tagName).toBe("SUP");
    expect(screen.getByText("2", { selector: "sub" }).tagName).toBe("SUB");
    const cell = screen.getByText("Wide") as HTMLTableCellElement;
    expect(cell.colSpan).toBe(2);
    expect(cell.rowSpan).toBe(3);
  });

  it("drops a cell span that is not a whole number from 2 to 1000, and every other attribute", () => {
    renderHtml(
      '<table><tbody><tr><td colspan="x" rowspan="1001" onclick="alert(1)" style="color:red">A</td>' +
        '<td colspan="1" rowspan="-2">B</td></tr></tbody></table>',
    );

    for (const name of ["A", "B"]) {
      const cell = screen.getByText(name) as HTMLTableCellElement;
      expect(cell.colSpan).toBe(1);
      expect(cell.rowSpan).toBe(1);
      expect(cell).not.toHaveAttribute("onclick");
      expect(cell).not.toHaveAttribute("style");
    }
  });

  it("links to a mail address", () => {
    renderHtml('<p><a href="mailto:a@b.test">write</a></p>');

    expect(screen.getByRole("link", { name: "write" })).toHaveAttribute("href", "mailto:a@b.test");
  });

  it("shows a link to another scheme as text only", () => {
    renderHtml('<p><a href="javascript:alert(1)">click</a></p>');

    expect(screen.getByText("click")).toBeInTheDocument();
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("shows a script tag as text only", () => {
    renderHtml("<p>Hi</p><script>alert(1)</script>");

    expect(document.querySelector("script")).toBeNull();
    expect(screen.getByText("Hi")).toBeInTheDocument();
    expect(screen.getByText("alert(1)")).toBeInTheDocument();
  });

  it("drops the attributes of a tag it keeps", () => {
    renderHtml('<p onclick="alert(1)" style="color:red" class="x">Plain</p>');

    const paragraph = screen.getByText("Plain");
    expect(paragraph).not.toHaveAttribute("onclick");
    expect(paragraph).not.toHaveAttribute("style");
  });

  it("shows an image as a chip with its description", () => {
    renderHtml('<p><img src="https://x.test/a.png" alt="A knight"></p>');

    expect(screen.getByText("Image: A knight")).toBeInTheDocument();
    expect(document.querySelector("img")).toBeNull();
  });

  it("shows an image without a description as a plain chip", () => {
    renderHtml('<p><img src="https://x.test/a.png"></p>');

    expect(screen.getByText("Image")).toBeInTheDocument();
  });

  it("shows a video as a link to its source", () => {
    renderHtml('<iframe src="https://www.youtube.com/embed/abc"></iframe>');

    expect(screen.getByRole("link", { name: "YouTube video" })).toHaveAttribute(
      "href",
      "https://www.youtube.com/embed/abc",
    );
    expect(document.querySelector("iframe")).toBeNull();
  });

  it("names a video by the title the renderer writes", () => {
    renderHtml(
      '<iframe src="https://www.youtube.com/embed/abc?start=90" title="Opening moves"></iframe>',
    );

    expect(screen.getByRole("link", { name: "YouTube video: Opening moves" })).toHaveAttribute(
      "href",
      "https://www.youtube.com/embed/abc?start=90",
    );
  });

  it.each([
    ["another host", "https://evil.test/embed/x"],
    ["a plain http address", "http://www.youtube.com/embed/x"],
    ["a YouTube page that is not an embed", "https://www.youtube.com/watch?v=x"],
    ["a data address", "data:text/html,<p>hi</p>"],
    ["a script address", "javascript:alert(1)"],
  ])("shows an iframe with %s as nothing", (_name, src) => {
    renderHtml(`<p>before</p><iframe src="${src}" title="Opening moves"></iframe>`);

    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.queryByText(/YouTube video/)).toBeNull();
    expect(document.querySelector("iframe")).toBeNull();
    expect(screen.getByText("before")).toBeInTheDocument();
  });

  it("shows a link to a data address as text only", () => {
    renderHtml('<p><a href="data:text/html,<p>hi</p>">open</a></p>');

    expect(screen.getByText("open")).toBeInTheDocument();
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("shows the text of a tag it does not keep", () => {
    renderHtml("<div><span>inside</span></div>");

    expect(screen.getByText("inside")).toBeInTheDocument();
  });
});
