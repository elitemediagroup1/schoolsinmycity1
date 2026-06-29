// Rate My Professors summary provider scaffold for Schools In My City.
// Intended use: server-side scheduled/cached snapshot, never client-side scraping.
// Input: configured school source URL or source query. Output: normalized average rating, difficulty, count, top professors, lastChecked.
// Replace parser with approved/licensed/imported data source before production launch.
export default async function handler(req, res) {
  const { school } = req.query || {};
  if (!school) return res.status(400).json({ error: 'Missing school parameter' });
  return res.status(200).json({
    source: 'Rate My Professors',
    school,
    status: 'linkout_or_import_required',
    averageRating: null,
    averageDifficulty: null,
    ratedProfessorCount: null,
    topProfessors: [],
    lastChecked: null
  });
}
