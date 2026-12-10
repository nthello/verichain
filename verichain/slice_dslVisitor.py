# Generated from slice_dsl.g4 by ANTLR 4.13.1
from antlr4 import *
if "." in __name__:
    from .slice_dslParser import slice_dslParser
else:
    from slice_dslParser import slice_dslParser

# This class defines a complete generic visitor for a parse tree produced by slice_dslParser.

class slice_dslVisitor(ParseTreeVisitor):

    # Visit a parse tree produced by slice_dslParser#config.
    def visitConfig(self, ctx:slice_dslParser.ConfigContext):
        return self.visitChildren(ctx)


    # Visit a parse tree produced by slice_dslParser#slice.
    def visitSlice(self, ctx:slice_dslParser.SliceContext):
        return self.visitChildren(ctx)


    # Visit a parse tree produced by slice_dslParser#request.
    def visitRequest(self, ctx:slice_dslParser.RequestContext):
        return self.visitChildren(ctx)


    # Visit a parse tree produced by slice_dslParser#vnf_type_list.
    def visitVnf_type_list(self, ctx:slice_dslParser.Vnf_type_listContext):
        return self.visitChildren(ctx)


    # Visit a parse tree produced by slice_dslParser#qos_decl.
    def visitQos_decl(self, ctx:slice_dslParser.Qos_declContext):
        return self.visitChildren(ctx)


    # Visit a parse tree produced by slice_dslParser#number.
    def visitNumber(self, ctx:slice_dslParser.NumberContext):
        return self.visitChildren(ctx)


    # Visit a parse tree produced by slice_dslParser#unit.
    def visitUnit(self, ctx:slice_dslParser.UnitContext):
        return self.visitChildren(ctx)


    # Visit a parse tree produced by slice_dslParser#topology.
    def visitTopology(self, ctx:slice_dslParser.TopologyContext):
        return self.visitChildren(ctx)


    # Visit a parse tree produced by slice_dslParser#vnf_decl.
    def visitVnf_decl(self, ctx:slice_dslParser.Vnf_declContext):
        return self.visitChildren(ctx)


    # Visit a parse tree produced by slice_dslParser#link_decl.
    def visitLink_decl(self, ctx:slice_dslParser.Link_declContext):
        return self.visitChildren(ctx)


    # Visit a parse tree produced by slice_dslParser#state_flow.
    def visitState_flow(self, ctx:slice_dslParser.State_flowContext):
        return self.visitChildren(ctx)


    # Visit a parse tree produced by slice_dslParser#state_rule.
    def visitState_rule(self, ctx:slice_dslParser.State_ruleContext):
        return self.visitChildren(ctx)


    # Visit a parse tree produced by slice_dslParser#tag_list.
    def visitTag_list(self, ctx:slice_dslParser.Tag_listContext):
        return self.visitChildren(ctx)



del slice_dslParser