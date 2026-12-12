const stateBrowser = document.getElementById('collegeStateBrowser');
const stateJump = document.getElementById('collegeStateJump');
const collegeQuery = document.getElementById('collegeSearch');
const collegeTag = document.getElementById('collegeTagFilter');

stateJump.addEventListener('change', () => {
  if (!stateJump.value) return;
  const card = stateBrowser.querySelector('a[href="colleges/' + stateJump.value + '/"]');
  if (card) {
    card.focus({preventScroll: true});
    card.scrollIntoView({block: 'start'});
  }
  stateJump.value = '';
});

function showCollegeStates() {
  stateBrowser.hidden = Boolean(collegeQuery.value.trim() || collegeTag.value);
}
collegeQuery.addEventListener('input', showCollegeStates);
collegeTag.addEventListener('change', showCollegeStates);
showCollegeStates();
