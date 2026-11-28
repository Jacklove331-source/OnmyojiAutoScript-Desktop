import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:oasx/views/calendar/task_calendar_view.dart';

class CalendarAdapter implements HttpClientAdapter {
  CalendarAdapter(this.reply);
  final Future<ResponseBody> Function(RequestOptions,int) reply;
  final requests=<RequestOptions>[];
  @override
  Future<ResponseBody> fetch(RequestOptions options, Stream<Uint8List>? stream, Future<void>? cancelFuture) {
    requests.add(options);return reply(options,requests.length);
  }
  @override
  void close({bool force=false}) {}
}

Map<String,dynamic> fixture(String account,{bool done=false, String last='pending', bool weeklyDone=false}) {
  final days=List.generate(7,(i)=>'2026-11-${9+i}'.replaceFirst('-9','-09'));
  Map<String,dynamic> row(String id,String name,String period,List rewards) => {
    'id':id,'command':id,'name':name,'period':period,'enabled':true,'rewards':rewards,'next_run':'2026-11-15 09:00:00',
    'done':id=='AreaBoss'?done:weeklyDone,'week_count':id=='AreaBoss'?(done?1:0):(id=='WeeklyTrifles'&&weeklyDone?1:0),
    'days':days.map((d)=>{'date':d,'done':id=='AreaBoss'?done&&d==days[5]:id=='WeeklyTrifles'&&weeklyDone&&d==days[1],
      'last_state':d==days[5]?last:'pending','count':0,'finished_at':'2026-11-14T12:00:00+08:00','source':'live'}).toList()};
  return {'version':1,'config':account,'today':days[5],'week_start':days.first,'week_end':days.last,'days':days,'generated_at':'2026-11-14 18:00:00',
    'summary':{'completed':done?1:0,'enabled':3,'jade_remaining':done?0:1,'ticket_remaining':1},'note':'执行成功自动勾选，奖励以游戏为准',
    'rows':[row('AreaBoss','地域鬼王','daily',[{'currency':'jade','kind':'free','detail':'挑战奖励'}]),
      row('Orochi','御魂','daily',[]),row('WeeklyTrifles','每周琐事','weekly',[{'currency':'ticket','kind':'free','detail':'图鉴分享'}])]};
}
ResponseBody reply(Map report)=>ResponseBody.fromString(jsonEncode(report),200,headers:{'content-type':['application/json']});

void main() {
  Widget view(Dio client,{String account='oas1'})=>MaterialApp(home:Scaffold(body:Padding(padding:const EdgeInsets.all(16),
    child:TaskCalendarView(server:'http://localhost:22267',config:account,client:client))));
  Future<void> flush(WidgetTester tester) async {await tester.pump();await tester.pump(const Duration(milliseconds:50));}
  Future<void> dispose(WidgetTester tester) async {await tester.pumpWidget(const SizedBox.shrink());await tester.pump();}
  setUp(() {});
  testWidgets('calendar reads only selected account and highlights both resource types',(tester) async {
    final a=CalendarAdapter((_,__)async=>reply(fixture('oas1')));final c=Dio()..httpClientAdapter=a;
    await tester.pumpWidget(view(c));await flush(tester);
    expect(a.requests.single.method,'GET');expect(a.requests.single.path,'http://localhost:22267/calendar/oas1');
    expect(find.text('勾玉'),findsOneWidget);expect(find.text('蓝票'),findsOneWidget);
    expect(find.byIcon(Icons.check_box_rounded),findsNothing);await dispose(tester);
  });
  testWidgets('polling adds check only after a success report',(tester) async {
    final a=CalendarAdapter((_,i)async=>reply(fixture('oas1',done:i>1)));
    await tester.pumpWidget(view(Dio()..httpClientAdapter=a));await flush(tester);
    expect(find.byIcon(Icons.check_box_rounded),findsNothing);
    await tester.pump(const Duration(seconds:5));await flush(tester);
    expect(find.byIcon(Icons.check_box_rounded),findsOneWidget);await dispose(tester);
  });
  testWidgets('failed and deferred runs never show checked completion',(tester) async {
    for(final state in ['failed','deferred','unconfirmed','cancelled']) {
      await tester.pumpWidget(view(Dio()..httpClientAdapter=CalendarAdapter((_,__)async=>reply(fixture('oas1',last:state)))));
      await flush(tester);expect(find.byIcon(Icons.check_box_rounded),findsNothing);await dispose(tester);
    }
  });
  testWidgets('resource filter hides unrelated tasks without starting anything',(tester) async {
    final a=CalendarAdapter((_,__)async=>reply(fixture('oas1')));
    await tester.pumpWidget(view(Dio()..httpClientAdapter=a));await flush(tester);
    expect(find.text('御魂'),findsOneWidget);await tester.tap(find.text('只看勾玉 / 蓝票'));await tester.pump();
    expect(find.text('御魂'),findsNothing);expect(a.requests.every((r)=>r.method=='GET'),isTrue);await dispose(tester);
  });
  testWidgets('today view keeps an earlier weekly completion checked',(tester) async {
    await tester.pumpWidget(view(Dio()..httpClientAdapter=CalendarAdapter((_,__)async=>reply(fixture('oas1',weeklyDone:true)))));
    await flush(tester);await tester.tap(find.text('今日'));await tester.pump();
    expect(find.byIcon(Icons.check_box_rounded),findsOneWidget);expect(find.text('本周状态'),findsOneWidget);await dispose(tester);
  });
  testWidgets('old account response cannot overwrite newly selected account',(tester) async {
    final delayed=Completer<ResponseBody>();final a=CalendarAdapter((_,i)=>i==1?delayed.future:Future.value(reply(fixture('oas3',done:true))));
    final client=Dio()..httpClientAdapter=a;
    await tester.pumpWidget(view(client));await flush(tester);
    await tester.pumpWidget(view(client,account:'oas3'));await flush(tester);
    expect(find.byIcon(Icons.check_box_rounded),findsOneWidget);
    delayed.complete(reply(fixture('oas1',done:false)));await flush(tester);
    expect(find.byIcon(Icons.check_box_rounded),findsOneWidget);await dispose(tester);
  });
  testWidgets('mismatched account data and bad dates are rejected',(tester) async {
    for(final bad in [fixture('oas3'),{...fixture('oas1'),'days':List.filled(7,'bad')}]) {
      await tester.pumpWidget(view(Dio()..httpClientAdapter=CalendarAdapter((_,__)async=>reply(bad))));await flush(tester);
      expect(find.text('勾玉相关待办'),findsNothing);expect(find.byIcon(Icons.check_box_rounded),findsNothing);await dispose(tester);
    }
  });
  testWidgets('old backend 404 is not rendered as an empty completed calendar',(tester) async {
    await tester.pumpWidget(view(Dio()..httpClientAdapter=CalendarAdapter((_,__)async=>ResponseBody.fromString('{}',404))));await flush(tester);
    expect(find.textContaining('服务端尚未加载日程表'),findsOneWidget);expect(find.text('已完成'),findsNothing);await dispose(tester);
  });
  testWidgets('calendar fits compact window without vertical overflow',(tester) async {
    tester.view.physicalSize=const Size(850,650);tester.view.devicePixelRatio=1;
    addTearDown(tester.view.resetPhysicalSize);addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(view(Dio()..httpClientAdapter=CalendarAdapter((_,__)async=>reply(fixture('oas1',done:true)))));await flush(tester);
    expect(tester.takeException(),isNull);await dispose(tester);
  });
}
