import re
import sys

def minify_html(html):
    # Remove comments
    html = re.sub(r'<!--.*?-->', '', html, flags=re.DOTALL)
    # Remove extra whitespace
    html = re.sub(r'>\s+<', '><', html)
    # Remove leading/trailing whitespace
    html = '\n'.join(line.strip() for line in html.split('\n') if line.strip())
    return html

if __name__ == '__main__':
    with open('index.html', 'r', encoding='utf-8') as f:
        html = f.read()
    minified = minify_html(html)
    with open('index.min.html', 'w', encoding='utf-8') as f:
        f.write(minified)
    print('Minified HTML saved to index.min.html')