const {test}=require('node:test');
const assert=require('node:assert/strict');
const {parseFeatures,coordinatePoint}=require('./geocoder');
const {quotePoints}=require('./pricing');
test('Photon GeoJSON uses longitude first and builds a house address',()=>{
 const feature={geometry:{type:'Point',coordinates:[8.68,50.11]},properties:{street:'Mainzer Landstraße',housenumber:'10',city:'Frankfurt',country:'Germany'}};
 const a=parseFeatures({features:[feature,feature,{geometry:{type:'Point',coordinates:[0,999]},properties:{name:'bad'}}]});
 assert.deepEqual(a,[{name:'Mainzer Landstraße 10, Frankfurt, Germany',latitude:50.11,longitude:8.68}]);
});
test('coordinate fallback and non-demo price',()=>{
 const a=coordinatePoint(50.11,8.68),b=coordinatePoint(50.12,8.69);
 const q=quotePoints(a,b,0,'USDT');assert.equal(q.rub,q.driver+q.fee);assert.throws(()=>quotePoints(a,a,0,'USDT'));assert.throws(()=>quotePoints(a,coordinatePoint(0,0),0,'USDT'));
});
test('empty or invalid results',()=>{assert.deepEqual(parseFeatures(null),[]);assert.deepEqual(parseFeatures({features:[{}]}),[]);});
