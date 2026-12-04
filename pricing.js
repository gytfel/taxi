const PLACES = [
 {name:'Красная площадь',latitude:55.7539,longitude:37.6204},
 {name:'Парк Горького',latitude:55.7297,longitude:37.6037},
 {name:'Москва-Сити',latitude:55.7496,longitude:37.5378},
 {name:'Киевский вокзал',latitude:55.7435,longitude:37.5674},
 {name:'ВДНХ',latitude:55.8297,longitude:37.6324},
];
const TARIFFS=[{name:'Эконом',base:149,perKm:32,mult:1},{name:'Комфорт',base:229,perKm:45,mult:1},{name:'Бизнес',base:399,perKm:70,mult:1}];
const FX={USDT:90,USDC:90,TON:270}; // fixed DEMO values, not market prices
function distance(a,b){const r=x=>x*Math.PI/180;const dlat=r(b.latitude-a.latitude),dlon=r(b.longitude-a.longitude);const h=Math.sin(dlat/2)**2+Math.cos(r(a.latitude))*Math.cos(r(b.latitude))*Math.sin(dlon/2)**2;return 6371*2*Math.asin(Math.sqrt(Math.min(1,h)));}
function quote(from,to,tariff,coin){if(from===to||!PLACES[from]||!PLACES[to]||!TARIFFS[tariff]||!FX[coin])throw Error('Invalid ride');const km=Math.max(1,Math.round(distance(PLACES[from],PLACES[to])*1.3*10)/10);const t=TARIFFS[tariff];const rub=Math.round(t.base+t.perKm*km);const fee=Math.round(rub*.1);return {km,minutes:Math.max(5,Math.round(km*3+4)),rub,fee,driver:rub-fee,crypto:(rub/FX[coin]).toFixed(4),coin};}
module.exports={PLACES,TARIFFS,FX,quote};
