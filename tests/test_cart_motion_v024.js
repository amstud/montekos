const assert = require('node:assert/strict');
const {harness} = require('./test_sales_ui_v019.js');
async function run() {
  const test=harness();await test.settle();
  const animations=[];
  const animate=function(frames,options) {const motion={target:this,frames,options,canceled:false,cancel(){this.canceled=true;}};animations.push(motion);return motion;};
  test.dialog.animate=animate;test.nodes.open.animate=animate;
  await test.nodes.open.click();assert.equal(test.dialog.open,true);assert.equal(animations.length,1);
  assert.deepEqual(Array.from(animations[0].frames,frame=>Object.keys(frame)),[['opacity'],['opacity']],'Motion never changes drawer geometry or touch hit targets');
  assert.equal(animations[0].options.duration,100);
  await test.nodes.close.click();assert.equal(test.dialog.open,false);assert.equal(test.body.style.position,'','Animation never delays Safari scroll unlock');
  assert.equal(animations[0].canceled,true);assert.equal(animations[1].target,test.nodes.open,'Closing only fades the launcher after the modal is already dismissed');
  await test.nodes.open.click();assert.equal(test.dialog.open,true);assert.equal(animations[1].canceled,true,'Rapid reopen cancels the previous response animation');
  await test.dialog.emit('close');assert.equal(test.dialog.open,true);assert.equal(test.body.style.position,'fixed','A queued native close event cannot unlock a newly reopened basket');
  await test.nodes.close.click();assert.equal(test.dialog.open,false);assert.equal(test.body.style.position,'');
  const quiet=harness({reduced:true});await quiet.settle();let quietAnimations=0;quiet.dialog.animate=quiet.nodes.open.animate=()=>{quietAnimations++;};
  await quiet.nodes.open.click();await quiet.nodes.close.click();assert.equal(quiet.dialog.open,false);assert.equal(quietAnimations,0,'Reduced motion skips the animation API entirely');
  const legacy=harness();await legacy.settle();await legacy.nodes.open.click();await legacy.nodes.close.click();
  assert.equal(legacy.dialog.open,false);assert.equal(legacy.body.style.position,'','Missing Web Animations support does not affect older Safari controls');
  const rejected=harness();await rejected.settle();rejected.dialog.animate=()=>{throw Error('Unsupported animation');};
  await rejected.nodes.open.click();await rejected.nodes.close.click();assert.equal(rejected.dialog.open,false);
  console.log('Cart motion: paint-only 100 ms opening, immediate close/unlock, rapid reopen, stale native close events, reduced motion and missing/throwing Safari animation API passed.');
}
run().catch(error=>{console.error(error);process.exitCode=1;});
