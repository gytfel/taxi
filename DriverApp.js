import React,{useEffect,useRef,useState} from 'react';
import {AppState,SafeAreaView,ScrollView,Text,View,TouchableOpacity,StyleSheet,Alert} from 'react-native';
import MapView,{Marker,Polyline} from 'react-native-maps';
import usePassengerLocation from './usePassengerLocation';
import * as Location from 'expo-location';
const {normalizeFix}=require('./location.js');

const Button=({title,onPress})=><TouchableOpacity onPress={onPress} style={s.button}><Text style={s.buttonText}>{title}</Text></TouchableOpacity>;
export default function DriverApp({session,request,logout,onExpired}){
 const [online,setOnline]=useState(false),[active,setActive]=useState(AppState.currentState==='active'),[order,setOrder]=useState(null),[history,setHistory]=useState([]),[status,setStatus]=useState('Не на линии');
 const gps=usePassengerLocation(online);
 const fix=useRef(null);fix.current=gps.fix;const gpsStatus=useRef(gps.status);gpsStatus.current=gps.status;
 const mutex=useRef(false),generation=useRef(0),lastOrder=useRef(null);lastOrder.current=order;
 const api=(path,body)=>request(path,body,session.token);
 useEffect(()=>{const sub=AppState.addEventListener('change',x=>setActive(x==='active'));return()=>sub.remove();},[]);
 async function action(fn){if(mutex.current)return;mutex.current=true;try{await fn();}catch(e){if(e.status===401)await onExpired();else setStatus(e.message);}finally{mutex.current=false;}}
 async function refresh(){await action(async()=>{setOrder(await api('/v1/driver/current'));setHistory(await api('/v1/driver/history'));});}
 useEffect(()=>{refresh();},[]);
 useEffect(()=>{
   if(!online||!active)return;
   const epoch=++generation.current;
   let disposed=false;
   const tick=()=>action(async()=>{
     let p=fix.current;
     if(p&&Date.now()-p.timestamp>25000&&gpsStatus.current==='ready'){
       p=normalizeFix(await Location.getCurrentPositionAsync({accuracy:Location.Accuracy.High}));
     }
     if(disposed||generation.current!==epoch||AppState.currentState!=='active')return;
     if(!p||Date.now()-p.timestamp>45000){setStatus('Ожидаем свежую позицию GPS');return;}
     await api('/v1/driver/position',{latitude:p.latitude,longitude:p.longitude});
     if(disposed||generation.current!==epoch)return;
     const o=await api('/v1/driver/match',{});
     if(!disposed&&generation.current===epoch){setOrder(o);setStatus(o?'Заказ назначен':'Ищем заказ поблизости');}
   });
   const id=setInterval(tick,5000);tick();
   return()=>{disposed=true;clearInterval(id);generation.current++;};
 },[online,active]);
 useEffect(()=>{
   if(online&&active)return;
   const epoch=++generation.current;
   let disposed=false,stopped=false;
   const stop=async()=>{
     if(stopped||disposed||generation.current!==epoch||mutex.current)return;
     await action(async()=>{await api('/v1/driver/offline',{});stopped=true;if(!disposed)setStatus('Не на линии');});
   };
   stop();const timer=setInterval(stop,5000);
   return()=>{disposed=true;clearInterval(timer);};
 },[online,active]);
 function goOnline(){Alert.alert('Выйти на линию','В тестовом режиме координаты будут отправляться серверу каждые 5 секунд, а ближайшие заказы назначаться автоматически. Пассажир назначенного заказа увидит вашу позицию. Используйте только тестовые данные.',[{text:'Отмена'},{text:'Согласен',onPress:()=>{setOnline(true);gps.enable();}}]);}
 function advance(){if(!order)return;action(async()=>{const result=await api('/v1/driver/orders/'+order.id+'/transition',{expected_step:order.step,action:'advance'});setOrder(result.step===3?null:result);setHistory(await api('/v1/driver/history'));});}
 function exit(){if(mutex.current)return;setOnline(false);gps.stop();action(async()=>{await api('/v1/driver/offline',{});await logout();});}
 const p=order?.pickup||gps.fix||{latitude:55.755,longitude:37.62};
 return <SafeAreaView style={s.safe}><ScrollView contentContainerStyle={s.content}><Text style={s.title}>Водитель · DEMO</Text><Text style={s.text}>{session.user.name}</Text><Text style={s.text}>Аккаунт не верифицирован. Только тестовые поездки.</Text><View style={s.panel}><Text style={s.title}>{status}</Text><Text style={s.text}>GPS: {gps.status}</Text><Button title={online?'Уйти с линии':'Выйти на линию'} onPress={()=>{if(online){setOnline(false);gps.stop();}else goOnline();}}/>{online&&<Button title="Повторить запрос GPS" onPress={gps.enable}/>}<Button title="Обновить заказ и историю" onPress={refresh}/></View>
 <View style={s.map}><MapView key={order?.id||'idle'} style={StyleSheet.absoluteFill} initialRegion={{latitude:p.latitude,longitude:p.longitude,latitudeDelta:.06,longitudeDelta:.06}}>{gps.fix&&<Marker coordinate={gps.fix} title="Водитель" pinColor="#f97316"/>}{order&&<><Marker coordinate={order.pickup} title="Подача"/><Marker coordinate={order.destination} title="Назначение"/><Polyline coordinates={order.route?.geometry||[order.pickup,order.destination]} strokeWidth={4} strokeColor="#65a30d"/></>}</MapView></View>
 {order&&<View style={s.panel}><Text style={s.title}>{order.step===1?'Заказ назначен':'Поездка началась'}</Text><Text style={s.text}>{order.from} → {order.to}</Text><Text style={s.text}>{order.km} км · {order.minutes} мин</Text><Text style={s.text}>Тестовая выплата {order.driver} ₽</Text><Button title={order.step===1?'Начать поездку':'Завершить поездку'} onPress={advance}/></View>}
 <View style={s.panel}><Text style={s.title}>Завершённые поездки</Text><Text style={s.text}>Тестовые начисления: {history.reduce((a,b)=>a+b.driver,0)} ₽ (последние 100)</Text>{history.map(o=><Text key={o.id} style={s.text}>{o.from} → {o.to}: {o.driver} ₽</Text>)}</View><Button title="Выйти" onPress={exit}/></ScrollView></SafeAreaView>;
}
const s=StyleSheet.create({safe:{flex:1,backgroundColor:'#101719'},content:{padding:16,gap:12},panel:{padding:15,backgroundColor:'#192326',borderRadius:18,gap:10},title:{fontSize:21,fontWeight:'700',color:'#f4f8f8'},text:{color:'#a5b5b8',fontSize:14},button:{backgroundColor:'#b9f36b',padding:14,borderRadius:12},buttonText:{color:'#132015',fontWeight:'700',textAlign:'center'},map:{height:240,borderRadius:16,overflow:'hidden'}});