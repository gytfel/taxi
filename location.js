// Coordinates are deliberately kept on-device; this module makes no API calls.
function normalizeFix(fix){
  const c=fix?.coords;
  if(!c||!Number.isFinite(c.latitude)||!Number.isFinite(c.longitude)||
    Math.abs(c.latitude)>90||Math.abs(c.longitude)>180||
    !Number.isFinite(fix.timestamp)||fix.timestamp<=0)return null;
  return {latitude:c.latitude,longitude:c.longitude,
    accuracy:Number.isFinite(c.accuracy)&&c.accuracy>=0?c.accuracy:null,
    timestamp:fix.timestamp};
}
function acceptFix(previous,next){
  if(!next)return previous;
  return !previous||next.timestamp>=previous.timestamp?next:previous;
}
function mapRegion(fix){
  const delta=Math.min(1,Math.max(.006,(fix.accuracy||0)/35000));
  return {latitude:fix.latitude,longitude:fix.longitude,latitudeDelta:delta,longitudeDelta:delta};
}
module.exports={normalizeFix,acceptFix,mapRegion};
