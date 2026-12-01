// A disposable opaque-origin frame owns a CSP-restricted worker. No account,
// resume, cookies, tokens or application objects are passed to practice code.
const frameHtml = `<!doctype html><meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline' blob:; worker-src blob:; connect-src 'none'; base-uri 'none'; form-action 'none'"><script>
onmessage = event => {
  if(event.source !== parent || !event.data || event.data.type !== 'runr-practice') return;
  const {id,code,inputs} = event.data;
  let worker, timer;
  const finish = result => {clearTimeout(timer); if(worker) worker.terminate(); parent.postMessage({id,...result},'*');};
  try {
    const source = code + '\\n;self.onmessage = async event => {try {const results=[]; for(const input of event.data) results.push(await solve(input)); self.postMessage({results});} catch(error){self.postMessage({error:String(error.message || error).slice(0,500)});}};';
    const url = URL.createObjectURL(new Blob([source],{type:'text/javascript'}));
    worker = new Worker(url); URL.revokeObjectURL(url);
    worker.onmessage = e => finish(e.data && Array.isArray(e.data.results) ? {results:e.data.results} : {error:String(e.data?.error || 'No result returned').slice(0,500)});
    worker.onerror = () => finish({error:'Code could not run. Check the JavaScript syntax and solve(input) function.'});
    timer = setTimeout(() => finish({error:'Execution stopped after two seconds.'}),2000);
    worker.postMessage(inputs);
  } catch(error) {finish({error:'This browser could not start isolated practice. Please retry in a supported browser.'});}
};
</script>`;

export function runPractice(code, cases) {
  if (typeof code !== 'string' || code.length > 20000 || !Array.isArray(cases) || cases.length > 20) return Promise.reject(new Error('Keep practice code under 20,000 characters.'));
  return new Promise((resolve,reject) => {
    const frame = document.createElement('iframe'), id = crypto.randomUUID();
    frame.sandbox = 'allow-scripts'; frame.hidden = true; frame.title = 'Isolated coding practice';
    let timer;
    function cleanup(){clearTimeout(timer);window.removeEventListener('message',receive);frame.remove();}
    function receive(event){
      if(event.source !== frame.contentWindow || event.origin !== 'null' || event.data?.id !== id) return;
      const data = event.data;
      cleanup();
      if(data.error) reject(new Error(String(data.error).slice(0,500)));
      else if(!Array.isArray(data.results) || data.results.length !== cases.length) reject(new Error('The program did not return every test result.'));
      else try {resolve(cases.map((test,index) => ({input:test.input,expected:test.expected,actual:data.results[index],passed:JSON.stringify(test.expected) === JSON.stringify(data.results[index])})));}
      catch {reject(new Error('Return a JSON-serializable result for each test case.'));}
    }
    window.addEventListener('message',receive);
    frame.onload = () => frame.contentWindow?.postMessage({type:'runr-practice',id,code,inputs:cases.map(c => c.input)},'*');
    timer = setTimeout(() => {cleanup();reject(new Error('Practice timed out. Your code was stopped.'));},5000);
    frame.srcdoc = frameHtml;
    document.body.appendChild(frame);
  });
}
