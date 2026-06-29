// Example Next.js / serverless handler for the live Rori chat agent.
// Install: npm i @anthropic-ai/sdk
// Env: ANTHROPIC_API_KEY=your_key
// This file is a scaffold. Static hosting will use the front-end fallback until this endpoint is wired.

import Anthropic from '@anthropic-ai/sdk';

const anthropic = new Anthropic({ apiKey: process.env.ANTHROPIC_API_KEY });

export default async function handler(req, res) {
  if (req.method !== 'POST') return res.status(405).json({ error: 'Method not allowed' });
  const { message, context, profiles } = req.body || {};
  const system = `You are Rori, the Schools In My City school guide. You help parents, students, and families compare school options from Pre-K through college, understand student services, build My Student Blueprint plans, and ask better questions. Be warm, practical, careful, and clear. Do not claim a school is objectively best. Do not provide legal, medical, or financial advice. When rules vary locally, tell the user what to verify and where to verify it.`;
  const completion = await anthropic.messages.create({
    model: 'claude-3-5-sonnet-latest',
    max_tokens: 900,
    system,
    messages: [{ role: 'user', content: `Context: ${JSON.stringify(context||{})}\nProfiles: ${JSON.stringify(profiles||[])}\nUser: ${message}` }]
  });
  res.status(200).json({ reply: completion.content?.[0]?.text || 'I can help you think through the next step.' });
}
