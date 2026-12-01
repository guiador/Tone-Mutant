package org.tonemutant.android;

import android.test.ActivityInstrumentationTestCase2;
import android.view.*;
import android.view.accessibility.AccessibilityNodeInfo;
import android.widget.*;
import java.util.*;

/** Device tests inspect native accessibility properties, not the spoken TalkBack experience. */
@SuppressWarnings("deprecation")
public class NativeAccessibilityTest extends ActivityInstrumentationTestCase2<MainActivity> {
    public NativeAccessibilityTest(){super(MainActivity.class);}
    private List<View> views(View v){List<View> result=new ArrayList<>();result.add(v);if(v instanceof ViewGroup){ViewGroup g=(ViewGroup)v;for(int i=0;i<g.getChildCount();i++)result.addAll(views(g.getChildAt(i)));}return result;}
    private void section(int index)throws Throwable{runTestOnUiThread(()->{for(View view:views(getActivity().getWindow().getDecorView()))if(view instanceof Spinner&&("section_spinner".equals(view.getTag())||"Sección de Tone Mutant".contentEquals(view.getContentDescription()))){((Spinner)view).setSelection(index);break;}});getInstrumentation().waitForIdleSync();}
    public void testLaunchUsesNativeControlsAndNoAutomaticMidiWrites()throws Throwable {
        getActivity();getInstrumentation().waitForIdleSync();runTestOnUiThread(()->{int buttons=0;for(View v:views(getActivity().getWindow().getDecorView()))if(v instanceof Button){buttons++;assertTrue(((Button)v).getText().length()>0);assertTrue(v.getMinimumHeight()>=48*getActivity().getResources().getDisplayMetrics().density-1);}assertTrue(buttons>=5);assertFalse(((ToneApp)getActivity().getApplication()).transport.connected());});
    }
    public void testSliderExposesNativeRangeAndKeyboardFocus()throws Throwable {
        getActivity();section(1);runTestOnUiThread(()->{int sliders=0;for(View v:views(getActivity().getWindow().getDecorView()))if(v instanceof SeekBar){sliders++;assertNotNull(v.getContentDescription());assertTrue(v.isFocusable());AccessibilityNodeInfo node=v.createAccessibilityNodeInfo();assertNotNull(node.getRangeInfo());assertTrue(node.getRangeInfo().getMax()>node.getRangeInfo().getMin());node.recycle();}assertEquals(13,sliders);});
    }
    public void testEveryTextInputHasLabelRelationship()throws Throwable {
        getActivity();for(int section:new int[]{0,1,7,8,10,11}){section(section);runTestOnUiThread(()->{List<View> all=views(getActivity().getWindow().getDecorView());for(View v:all)if(v instanceof EditText){assertTrue(v.getId()!=View.NO_ID);boolean found=false;for(View label:all)if(label instanceof TextView&&label.getLabelFor()==v.getId())found=true;assertTrue("Input lacks native label",found);}});}
    }
    public void testExperimentalControlsStartDisabled()throws Throwable {
        getActivity();section(10);runTestOnUiThread(()->{boolean check=false,disabled=false;for(View v:views(getActivity().getWindow().getDecorView())){if(v instanceof CheckBox){check=true;assertFalse(((CheckBox)v).isChecked());}if(v instanceof SeekBar&&!v.isEnabled())disabled=true;}assertTrue(check);assertTrue(disabled);});
    }
    public void testAllSectionsRenderWithoutDevice()throws Throwable {getActivity();for(int i=0;i<13;i++)section(i);}
}
