/* Polsia Free v1 — commerce and learning platform reference registries.
   Metadata only. No platform credentials are stored here; nothing is gated by
   any marketplace, and no course or logo content is copied. */

export const COMMERCE_CHANNELS = [
  { id: 'amazon', segment: 'global-b2c', ownAccount: true },
  { id: 'ebay', segment: 'global-c2c-b2c', ownAccount: true },
  { id: 'alibaba', segment: 'global-b2b', ownAccount: true },
  { id: 'aliexpress', segment: 'global-b2c', ownAccount: true },
  { id: 'temu', segment: 'global-b2c', ownAccount: true },
  { id: 'shein', segment: 'global-b2c', ownAccount: true },
  { id: 'rakuten', segment: 'global-b2c', ownAccount: true },
  { id: 'mercadolibre', segment: 'latam', ownAccount: true },
  { id: 'onbuy', segment: 'uk', ownAccount: true, note: 'Does not compete with its sellers' },
  { id: 'argos', segment: 'uk', ownAccount: true },
  { id: 'currys', segment: 'uk', ownAccount: true },
  { id: 'zalando', segment: 'eu-fashion', ownAccount: true },
  { id: 'asos', segment: 'uk-fashion', ownAccount: true },
  { id: 'etsy', segment: 'handmade', ownAccount: true },
  { id: 'vinted', segment: 'secondhand', ownAccount: true },
  { id: 'depop', segment: 'secondhand', ownAccount: true },
  { id: 'stockx', segment: 'authenticated', ownAccount: true },
  { id: 'faire', segment: 'b2b-wholesale', ownAccount: true },
  { id: 'ankorstore', segment: 'eu-b2b', ownAccount: true }
];

export const WEB3_COMMERCE = [
  { id: 'particl', kind: 'p2p-market', note: 'PART token, two-party escrow' },
  { id: 'syscoin-blockmarket', kind: 'p2p-market', note: 'Bitcoin/Ethereum compatible layers' },
  { id: 'bitbay', kind: 'p2p-market', note: 'Double-deposit escrow' },
  { id: 'boson', kind: 'protocol', note: 'Redeemable rNFTs for physical goods' },
  { id: 'origin-dshop', kind: 'protocol', note: 'IPFS-hosted storefronts' },
  { id: 'request-network', kind: 'invoicing', note: 'Crypto invoices; aligns with our invoice flow' },
  { id: 'opensea', kind: 'nft-market', note: 'Non-custodial wallet required' },
  { id: 'blur', kind: 'nft-market', note: 'Non-custodial wallet required' },
  { id: 'rarible', kind: 'nft-market', note: 'Multi-chain, community governed' },
  { id: 'openbazaar', kind: 'historic', note: 'Shut down; inspired modern alternatives' }
];

export const LEARNING_SOURCES = [
  { id: 'freecodecamp', type: 'open-source', free: true, priority: 1 },
  { id: 'khan-academy', type: 'non-profit', free: true, priority: 2 },
  { id: 'wikiversity', type: 'open', free: true, priority: 3 },
  { id: 'p2pu', type: 'peer-learning', free: true, priority: 4 },
  { id: 'codecademy', type: 'marketplace', free: 'partial' },
  { id: 'treehouse', type: 'marketplace', free: 'partial' },
  { id: 'coursera', type: 'academic', free: 'partial' },
  { id: 'edx', type: 'academic', free: 'partial' },
  { id: 'futurelearn', type: 'academic', free: 'partial' },
  { id: 'pluralsight', type: 'paid' },
  { id: 'datacamp', type: 'paid' },
  { id: 'linkedin-learning', type: 'paid' },
  { id: 'masterclass', type: 'paid' },
  { id: 'domestika', type: 'paid' },
  { id: 'udemy', type: 'open-market' },
  { id: 'skillshare', type: 'subscription' },
  { id: 'teachable', type: 'creator-school' },
  { id: 'kajabi', type: 'creator-school' },
  { id: 'thinkific', type: 'creator-school' },
  { id: 'outschool', type: 'p2p-classes' },
  { id: 'open-campus', type: 'web3', note: 'On-chain credentials; own wallet' },
  { id: 'bitdegree', type: 'web3', note: 'Crypto rewards' },
  { id: 'rabbithole', type: 'web3', note: 'Learn-to-earn tasks' },
  { id: 'galxe', type: 'web3', note: 'On-chain tasks and credentials' }
];

export function freeLearningSources() {
  return LEARNING_SOURCES.filter(s => s.free === true).sort((a, b) => a.priority - b.priority);
}

export const PRINCIPLES = [
  'No platform is "connected" until the person supplies their own credentials',
  'No feature is unlocked by listing or selling on any marketplace',
  'Web3 actions need the person\'s wallet and per-transaction approval',
  'Free/open learning sources come first; paid courses are optional inputs',
  'No course, logo or marketplace code is copied into this app'
];

if (typeof window !== 'undefined') {
  window.PFV1_MARKETPLACES = {
    COMMERCE_CHANNELS, WEB3_COMMERCE, LEARNING_SOURCES,
    freeLearningSources, PRINCIPLES
  };
}
