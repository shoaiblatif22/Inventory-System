// Documentation site for Inventory System. Pages live in content/.
const repo = 'https://github.com/shoaiblatif22/Inventory-System';

/** @type {import('@docusaurus/types').Config} */
module.exports = {
  title: 'Inventory System',
  tagline: 'Inventory management API for small and medium businesses',
  url: 'https://shoaiblatif22.github.io',
  baseUrl: '/Inventory-System/',
  organizationName: 'shoaiblatif22',
  projectName: 'Inventory-System',
  onBrokenLinks: 'throw',
  markdown: {
    format: 'detect', // .md files are CommonMark (README-style autolinks), .mdx is MDX
    mermaid: true,
    hooks: { onBrokenMarkdownLinks: 'throw' },
  },
  themes: ['@docusaurus/theme-mermaid'],
  presets: [
    [
      'classic',
      {
        docs: {
          path: 'content',
          routeBasePath: '/',
          sidebarPath: require.resolve('./sidebars.js'),
          editUrl: `${repo}/edit/main/docs/`,
        },
        blog: false,
        pages: false,
      },
    ],
  ],
  themeConfig: {
    navbar: {
      title: 'Inventory System',
      items: [{ href: repo, label: 'GitHub', position: 'right' }],
    },
    colorMode: { respectPrefersColorScheme: true },
  },
};
