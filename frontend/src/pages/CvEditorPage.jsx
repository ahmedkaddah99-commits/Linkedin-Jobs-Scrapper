import { useEffect, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { useSession } from '../context/SessionContext';
import CvQuality from '../components/cvCustomization/CvQuality.jsx';
import { normalizeCv } from '../lib/cvCustomization.js';
import '../components/cvCustomization/cvCustomization.css';

function editorProfile(cv, original) {
  return {...original,...cv,role_title:cv.headline,competencies:cv.skills,recent_experience:cv.experience,
    education:cv.education.map(e=>({degree_title:e.title,institution:e.company,period:e.period,details:e.bullets})),
    custom_sections:cv.custom.map(e=>({heading:e.title,lines:e.bullets}))};
}
export default function CvEditorPage() {
  const {request}=useSession(),{assetId}=useParams(),navigate=useNavigate(),[params]=useSearchParams();
  const [cv,setCv]=useState(null),[original,setOriginal]=useState({}),[document,setDocument]=useState(null),[revision,setRevision]=useState(0);
  const [loading,setLoading]=useState(true),[error,setError]=useState(''),[busy,setBusy]=useState(false),[dirty,setDirty]=useState(false),[history,setHistory]=useState([]);
  const [analysis,setAnalysis]=useState(null),[exportMenu,setExportMenu]=useState(false);
  useEffect(()=>{
    let active=true;setLoading(true);
    request(`/documents/assets/${encodeURIComponent(assetId)}/editor`,{timeoutMs:60000}).then(data=>{
      if(!active)return;
      setOriginal(data.editor.profile);setCv(normalizeCv({...data.editor.profile,order:data.editor.section_order}));setDocument(data.document);setRevision(data.editor.revision || 0);setDirty(false);
    }).catch(e=>{if(active)setError(e.message);}).finally(()=>{if(active)setLoading(false);});
    return ()=>{active=false;};
  },[assetId,request]);
  useEffect(()=>{if(!dirty)return;const stop=e=>{e.preventDefault();e.returnValue='';};window.addEventListener('beforeunload',stop);return ()=>window.removeEventListener('beforeunload',stop);},[dirty]);
  function edit(next){setHistory(h=>[...h.slice(-24),cv]);setCv(next);setDirty(true);}
  async function save(){
    setBusy(true);setError('');
    try{const data=await request(`/documents/assets/${encodeURIComponent(assetId)}/editor`,{method:'PUT',body:{base_revision:revision,profile:editorProfile(cv,original)}});setRevision(data.editor.revision);setOriginal(data.editor.profile);setDocument(data.document);setDirty(false);}
    catch(e){setError(e.message);}finally{setBusy(false);}
  }
  async function download(format){
    setBusy(true);setError('');setExportMenu(false);
    try{const result=await request('/cv-customization/export',{method:'POST',body:{asset_id:assetId,revision,cv,style:{font:'sans',accent:'#111111'},format},timeoutMs:90000});const url=URL.createObjectURL(new Blob([Uint8Array.from(atob(result.data_base64),c=>c.charCodeAt(0))],{type:result.mime_type}));const a=window.document.createElement('a');a.href=url;a.download=result.filename;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
    catch(e){setError(e.message);}finally{setBusy(false);}
  }
  if(loading)return <div className="cv-loading" role="status">Loading resume...</div>;
  if(!cv)return <div className="cv-error" role="alert">{error}<Link to="/documents">Back to Resume</Link></div>;
  return <div className="cv-resume-workspace"><header className="cv-resume-toolbar"><Link to="/documents" className="cv-close" aria-label="Close resume editor">×</Link><strong>{document?.display_name || cv.name || 'Resume'} · {cv.headline}</strong><div><button type="button" className="cv-secondary" disabled={!history.length} onClick={()=>{setCv(history.at(-1));setHistory(history.slice(0,-1));setDirty(true);}}>Undo</button><button type="button" className="cv-primary" disabled={busy || !dirty} onClick={save}>{busy ? 'Saving...' : dirty ? 'Save changes' : 'Saved'}</button><div className="cv-mode-menu"><button type="button" className="cv-secondary" disabled={busy} onClick={()=>setExportMenu(!exportMenu)}>↓ Export</button>{exportMenu && <div className="cv-mode-popover"><button type="button" onClick={()=>download('pdf')}>Download PDF</button><button type="button" onClick={()=>download('docx')}>Download DOCX</button></div>}</div>{params.get('job') && <button type="button" className="cv-primary" disabled={dirty || busy} onClick={()=>navigate(`/jobs/${encodeURIComponent(params.get('job'))}?customize=1&cv=${encodeURIComponent(assetId)}`)}>Continue to job</button>}</div></header>{error && <p className="cv-error" role="alert">{error}</p>}<CvQuality cv={cv} request={request} assetId={assetId} revision={revision} onChange={edit} savedAnalysis={analysis} onReport={setAnalysis}/></div>;
}
