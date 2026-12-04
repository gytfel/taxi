import {useEffect,useRef,useState} from 'react';
import {AppState,Linking} from 'react-native';
import * as Location from 'expo-location';
const {normalizeFix,acceptFix}=require('./location.js');

export default function usePassengerLocation(active){
  const [foreground,setForeground]=useState(AppState.currentState!=='background'&&AppState.currentState!=='inactive');
  const [fix,setFix]=useState(null);
  const [status,setStatus]=useState('idle');
  const [canAsk,setCanAsk]=useState(true);
  const [enabled,setEnabled]=useState(true);
  const [attempt,setAttempt]=useState(0);
  const ask=useRef(false);
  useEffect(()=>{
    const sub=AppState.addEventListener('change',state=>setForeground(state==='active'));
    return ()=>sub.remove();
  },[]);
  useEffect(()=>{
    if(!active||!foreground||!enabled){setFix(null);setStatus(enabled?'paused':'off');return;}
    let disposed=false, subscription=null,timer=null;
    const valid=()=>!disposed;
    const clearTimer=()=>{if(timer!==null){clearTimeout(timer);timer=null;}};
    const update=raw=>{
      if(!valid())return;
      const next=normalizeFix(raw);
      if(!next)return;
      clearTimer();
      setFix(prev=>acceptFix(prev,next));
      setStatus('ready');
    };
    const fail=()=>{
      if(!valid())return;
      clearTimer();
      setStatus('error');
    };
    (async()=>{
      try{
        setStatus('checking');
        setFix(null);
        let permission=await Location.getForegroundPermissionsAsync();
        if(!valid())return;
        if(!permission.granted&&ask.current&&permission.canAskAgain){
          ask.current=false;
          permission=await Location.requestForegroundPermissionsAsync();
        }
        ask.current=false;
        if(!valid())return;
        setCanAsk(permission.canAskAgain);
        if(!permission.granted){setStatus('denied');return;}
        const services=await Location.hasServicesEnabledAsync();
        if(!valid())return;
        if(!services){setStatus('disabled');return;}
        setStatus('locating');
        timer=setTimeout(()=>{if(valid())setStatus(old=>old==='locating'?'slow':old);},20000);
        const sub=await Location.watchPositionAsync({accuracy:Location.Accuracy.High,timeInterval:3000,distanceInterval:5},update,fail);
        if(!valid()){sub.remove();return;}
        subscription=sub;
      }catch(e){if(valid()){ask.current=false;fail();}}
    })();
    return ()=>{disposed=true;clearTimer();subscription?.remove();};
  },[active,foreground,enabled,attempt]);
  function enable(){ask.current=true;setEnabled(true);setAttempt(n=>n+1);}
  function stop(){ask.current=false;setEnabled(false);setFix(null);}
  return {fix:active&&foreground&&enabled?fix:null,status,canAsk,enable,stop,openSettings:()=>Linking.openSettings()};
}
