import { Pipe, PipeTransform } from '@angular/core';
import { DomSanitizer, SafeHtml } from '@angular/platform-browser';

/**
 * Minimal Markdown → HTML pipe for the weekly analyst report.
 * Supports: #/##/### headings, **bold**, *italic*, `code`, - lists,
 * numbered lists, | tables |, --- rules, paragraphs, line breaks.
 * Input is HTML-escaped first, so output is safe for our own generated
 * report content (Bedrock/template — never user-supplied HTML).
 */
@Pipe({ name: 'markdown', standalone: true })
export class MarkdownPipe implements PipeTransform {
  constructor(private sanitizer: DomSanitizer) {}

  transform(value: string | null | undefined): SafeHtml {
    if (!value) return this.sanitizer.bypassSecurityTrustHtml('');
    const esc = (s: string) => s
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

    const lines = value.split(/\r?\n/);
    const out: string[] = [];
    let inList = false;
    let listTag = 'ul';
    let inTable = false;
    let tableRows: string[] = [];

    const inline = (s: string) => esc(s)
      .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
      .replace(/\*([^*]+)\*/g, '<em>$1</em>')
      .replace(/`([^`]+)`/g, '<code>$1</code>')
      .replace(/\[([^\]]+)\]\(([^)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');

    const flushTable = () => {
      if (!tableRows.length) return;
      const header = tableRows[0];
      const body = tableRows.slice(2); // skip header + separator
      let html = '<table><thead><tr>';
      header.split('|').filter(c => c.trim()).forEach(c => {
        html += `<th>${inline(c.trim())}</th>`;
      });
      html += '</tr></thead><tbody>';
      body.forEach(row => {
        html += '<tr>';
        row.split('|').filter(c => c.trim()).forEach(c => {
          html += `<td>${inline(c.trim())}</td>`;
        });
        html += '</tr>';
      });
      html += '</tbody></table>';
      out.push(html);
      tableRows = [];
      inTable = false;
    };

    for (const raw of lines) {
      const line = raw.trimEnd();

      // Table row
      if (line.trim().startsWith('|') && line.trim().endsWith('|')) {
        if (!inTable) inTable = true;
        // skip separator rows like |---|---|
        if (!/^\|[\s\-:|]+\|$/.test(line.trim())) {
          tableRows.push(line.trim());
        }
        continue;
      } else if (inTable) {
        flushTable();
      }

      if (inList && !/^\s*([-*]|\d+\.)\s+/.test(line)) {
        out.push(`</${listTag}>`);
        inList = false;
      }

      if (!line.trim()) { out.push(''); continue; }

      let m: RegExpMatchArray | null;
      if ((m = line.match(/^(#{1,4})\s+(.*)/))) {
        const lvl = m[1].length;
        out.push(`<h${lvl}>${inline(m[2])}</h${lvl}>`);
      } else if (/^---+$/.test(line.trim())) {
        out.push('<hr>');
      } else if ((m = line.match(/^\s*[-*]\s+(.*)/))) {
        if (!inList || listTag !== 'ul') { if (inList) out.push(`</${listTag}>`); out.push('<ul>'); inList = true; listTag = 'ul'; }
        out.push(`<li>${inline(m[1])}</li>`);
      } else if ((m = line.match(/^\s*\d+\.\s+(.*)/))) {
        if (!inList || listTag !== 'ol') { if (inList) out.push(`</${listTag}>`); out.push('<ol>'); inList = true; listTag = 'ol'; }
        out.push(`<li>${inline(m[1])}</li>`);
      } else {
        out.push(`<p>${inline(line)}</p>`);
      }
    }
    if (inList) out.push(`</${listTag}>`);
    if (inTable) flushTable();

    const html = out.join('\n')
      .replace(/<p>\s*<\/p>/g, '')
      .replace(/(<\/(?:ul|ol|table|h\d|p)>|<hr>)\n+(<)/g, '$1$2')
      .replace(/\n{3,}/g, '\n\n');
    return this.sanitizer.bypassSecurityTrustHtml(html);
  }
}
