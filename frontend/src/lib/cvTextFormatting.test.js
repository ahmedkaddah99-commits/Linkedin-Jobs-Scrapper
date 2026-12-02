import test from 'node:test';
import assert from 'node:assert/strict';
import { setCvField, reconcileTextFormats, formattedText } from './cvTextFormatting.js';

test('bold is removed explicitly and follows a reordered bullet without moving to an unchanged duplicate',()=>{
  const cv={summary:'A summary',experience:[{bullets:['First bullet','Second bullet']}],projects:[],education:[],custom:[],text_formats:{'experience.0.bullets.0':{text:'First bullet',bold:[[0,5]]}}};
  const moved={...cv,experience:[{bullets:['Second bullet','First bullet']}]};
  assert.deepEqual(reconcileTextFormats(cv,moved).text_formats,{'experience.0.bullets.1':cv.text_formats['experience.0.bullets.0']});
  assert.equal(reconcileTextFormats(cv,setCvField(cv,'experience.0.bullets.0','First bullet',[])).text_formats,undefined);
  const duplicate={...cv,experience:[{bullets:['First bullet','First bullet']}]};
  assert.equal(reconcileTextFormats(duplicate,{...duplicate,experience:[{bullets:['Changed','First bullet']}]}).text_formats,undefined);
});
test('formatting escapes target content and merges overlapping ranges without duplicating text',()=>{
  assert.equal(formattedText('<script>',[[0,4],[2,8],[-1,3],[0,900]]),'<strong>&lt;script&gt;</strong>');
  assert.equal(formattedText('ABC',[[1,2]]),'A<strong>B</strong>C');
});
