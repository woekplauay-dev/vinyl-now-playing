// Draws the app icon and TV banner. Run: node design/icons.js (needs Playwright)
const { chromium } = require('playwright');
const fs = require('fs'), path = require('path');
const res = path.join(__dirname, '../app/src/main/res/drawable-nodpi');
const font = fs.readFileSync(path.join(__dirname, '../app/src/main/assets/inter-tight.woff2')).toString('base64');

const defs = `<defs>
<linearGradient id="sky" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#8f1f3f"/><stop offset=".45" stop-color="#e0532a"/><stop offset="1" stop-color="#ffb45c"/></linearGradient>
<linearGradient id="sun" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffe9b8"/><stop offset="1" stop-color="#ff9a4d"/></linearGradient>
<linearGradient id="shine" x1="0" y1="0" x2="1" y2="1"><stop offset=".2" stop-color="#fff" stop-opacity=".2"/><stop offset=".5" stop-color="#fff" stop-opacity="0"/><stop offset=".85" stop-color="#fff" stop-opacity=".12"/></linearGradient></defs>`;

// A record of radius 100 centred on 0,0 with the needle resting on it.
const record = `<circle cx="3" cy="6" r="101" fill="#000" opacity=".22"/><circle r="100" fill="#141113"/>
${[88, 76, 64, 52].map(r => `<circle r="${r}" fill="none" stroke="#3a3336" stroke-width="1.6"/>`).join('')}
<circle r="100" fill="url(#shine)"/><circle r="40" fill="url(#sun)"/><circle r="5" fill="#141113"/>
<g transform="translate(88,-84) rotate(107)"><path d="M0 0H118" stroke="#fff" stroke-width="8" stroke-linecap="round"/><rect x="100" y="-9" width="38" height="18" rx="9" fill="#fff"/></g>
<circle cx="88" cy="-84" r="17" fill="#141113"/><circle cx="88" cy="-84" r="7.5" fill="#fff"/>`;

const svg = (w, h, body) => `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}">${defs}${body}</svg>`;
const images = {
  // Launchers crop icons to a circle or square, so the record stays well inside.
  icon_back: svg(432, 432, '<rect width="432" height="432" fill="url(#sky)"/>'),
  icon_front: svg(432, 432, `<g transform="translate(208,224) scale(1)">${record}</g>`),
  banner: svg(640, 360, `<rect width="640" height="360" fill="url(#sky)"/><g transform="translate(470,188) scale(1.36)">${record}</g>
    <g fill="#fff" font-family="Icon" font-weight="700" font-size="66" letter-spacing="-1"><text x="42" y="170">What’s</text><text x="42" y="238">Playing?</text></g>`)
};

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 640, height: 432 } });
  for (const [name, image] of Object.entries(images)) {
    await page.setContent(`<style>@font-face{font-family:Icon;src:url(data:font/woff2;base64,${font});font-weight:100 900}body{margin:0}svg{display:block}</style>${image}`);
    await page.evaluate(() => document.fonts.load('700 66px Icon'));
    await page.locator('svg').screenshot({ path: path.join(res, name + '.png'), omitBackground: true });
  }
  await browser.close();
})();
